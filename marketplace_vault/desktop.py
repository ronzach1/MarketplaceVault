"""Tk Inventory Manager for the local synthetic vault."""
import csv
import sqlite3
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from cryptography.exceptions import InvalidTag

from .config import ConfigurationError
from .contract import ApiError
from .database import DatabaseBusy
from .demo import Demo
from .integrity import check_integrity
from .inventory import OrderConflict
from .recovery import create_snapshot

NAVY = "#142c38"
INK = "#163039"
MUTED = "#52676d"
PAGE = "#edf3f4"
WHITE = "#ffffff"
TEAL = "#15665a"
FONT = "Segoe UI"


class Manager:
    def __init__(self, root, demo):
        self.root = root
        self.demo = demo
        self.hold = demo.open_checkout()
        self.delivery = None
        self.status = tk.StringVar(value="Ready. Select a product or import the sample CSV.")
        self.market = tk.StringVar(value="Orchard")
        self.quantity = tk.StringVar(value="1")
        self.checkout = tk.StringVar(value=(
            f"{self.hold[0]} checkout resumed  /  {self.hold[1][:8]}" if self.hold else "No active checkout"
        ))
        root.title("MarketplaceVault | Inventory Manager")
        root.geometry("1120x628")
        root.minsize(1000, 600)
        root.configure(bg=PAGE)

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Vault.Treeview", background=WHITE, fieldbackground=WHITE, foreground=INK,
                        rowheight=32, borderwidth=0, font=(FONT, 10))
        style.configure("Vault.Treeview.Heading", background="#e8f1f2", foreground=INK, relief="flat",
                        font=(FONT, 9, "bold"), padding=8)
        style.map("Vault.Treeview", background=[("selected", "#d9ede8")],
                  foreground=[("selected", INK)])
        style.configure("TCombobox", padding=4)

        header = tk.Frame(root, bg=NAVY, padx=32, pady=20)
        header.pack(fill="x")
        self.label(header, "MarketplaceVault", 24, WHITE, NAVY, bold=True).pack(anchor="w")
        self.label(header, "Inventory Manager  /  Local simulation", 11, "#b8d6d5", NAVY).pack(anchor="w")

        page = tk.Frame(root, bg=PAGE, padx=28, pady=18)
        page.pack(expand=True, fill="both")
        summary = tk.Frame(page, bg=PAGE)
        summary.pack(fill="x", pady=(0, 14))
        self.metrics = {}
        for column, name in enumerate(("Available", "Reserved", "Fulfilled", "Quarantined")):
            summary.columnconfigure(column, weight=1, uniform="summary")
            card = tk.Frame(summary, bg=WHITE, padx=16, pady=9)
            card.grid(row=0, column=column, sticky="ew", padx=(0, 8) if column < 3 else 0)
            self.label(card, name, 10, MUTED).pack(anchor="w")
            self.metrics[name] = self.label(card, "0", 20, INK, bold=True)
            self.metrics[name].pack(anchor="w")

        card = tk.Frame(page, bg=WHITE, padx=14, pady=12)
        card.pack(fill="x", pady=(0, 14))
        bar = tk.Frame(card, bg=WHITE)
        bar.pack(fill="x", pady=(0, 8))
        self.label(bar, "Shared catalog", 14, INK, bold=True).pack(side="left")
        self.button(bar, "Sync stock", lambda: self.action(self.sync), primary=True).pack(side="right")
        self.button(bar, "Import CSV", lambda: self.action(self.import_csv)).pack(side="right", padx=8)
        fields = (
            ("name", "Product", 246), ("available", "Available", 96), ("reserved", "Reserved", 96),
            ("overdue", "Overdue", 86), ("sold", "Sold", 78), ("quarantined", "Quarantined", 108),
            ("orchard_advertised", "Orchard stock", 123), ("harbor_advertised", "Harbor stock", 123),
        )
        self.table = ttk.Treeview(card, columns=[field for field, _, _ in fields], show="headings",
                                  selectmode="browse", height=3, style="Vault.Treeview")
        for key, title, width in fields:
            self.table.heading(key, text=title)
            self.table.column(key, width=width, minwidth=62, anchor="w" if key == "name" else "center")
        self.table.pack(fill="x")

        operations = tk.Frame(page, bg=WHITE, padx=14, pady=12)
        operations.pack(fill="x", pady=(0, 12))
        self.label(operations, "Simulated checkout", 14, INK, bold=True).pack(anchor="w")
        bar = tk.Frame(operations, bg=WHITE)
        bar.pack(fill="x", pady=(7, 7))
        ttk.Combobox(bar, textvariable=self.market, values=("Orchard", "Harbor"), state="readonly",
                     width=11).pack(side="left", padx=(0, 8))
        self.label(bar, "Qty", 10, MUTED).pack(side="left", padx=(0, 4))
        ttk.Spinbox(bar, from_=1, to=500, increment=1, textvariable=self.quantity, width=5).pack(side="left")
        for label, handler in (("Reserve", self.reserve), ("Renew", self.renew), ("Fulfill", self.fulfill),
                               ("Cancel", self.cancel), ("Quarantine delivered", self.quarantine)):
            self.button(bar, label, lambda handler=handler: self.action(handler),
                        primary=label == "Reserve").pack(side="left", padx=(8, 0))
        self.label(operations, self.checkout, 10, MUTED).pack(anchor="w")

        footer = tk.Frame(page, bg=PAGE)
        footer.pack(fill="x")
        self.button(footer, "Refresh", lambda: self.action(self.refresh)).pack(side="right")
        self.button(footer, "Verify inventory", lambda: self.action(self.verify)).pack(side="right", padx=8)
        self.button(footer, "Create recovery snapshot", lambda: self.action(self.snapshot)).pack(side="right")
        status = self.label(footer, self.status, 10, INK, PAGE)
        status.configure(wraplength=550, justify="left")
        status.pack(side="left", fill="x", expand=True)
        self.refresh()

    @staticmethod
    def label(parent, value, size, color, background=WHITE, bold=False):
        data = {"textvariable": value} if isinstance(value, tk.Variable) else {"text": value}
        return tk.Label(parent, **data, bg=background, fg=color,
                        font=(FONT, size, "bold" if bold else "normal"), anchor="w")

    @staticmethod
    def button(parent, title, command, primary=False):
        return tk.Button(parent, text=title, command=command,
                         bg=TEAL if primary else "#e4efed", fg=WHITE if primary else INK,
                         activebackground="#c6e2da", activeforeground=INK, relief="flat",
                         padx=12, pady=4, font=(FONT, 9, "bold"), cursor="hand2")

    def action(self, handler):
        try:
            handler()
            self.refresh()
        except ApiError as error:
            self.status.set(error.body["message"])
        except (ValueError, csv.Error, OSError, ConfigurationError) as error:
            self.status.set(str(error) if not isinstance(error, OSError) else "The local file could not be accessed.")
        except (DatabaseBusy, sqlite3.Error):
            self.status.set("The database operation failed. Verify inventory before retrying.")
        except (InvalidTag, RuntimeError, OrderConflict):
            self.status.set("The checkout failed its consistency checks. Verify inventory before retrying.")

    def refresh(self):
        selected = self.table.selection()
        self.table.delete(*self.table.get_children())
        totals = dict.fromkeys(self.metrics, 0)
        for row in self.demo.stock():
            reserved = row["reserved_orchard"] + row["reserved_harbor"]
            self.table.insert("", "end", iid=str(row["product_id"]), values=(
                row["name"], row["available"], reserved, row["overdue_harbor"], row["sold"],
                row["quarantined"], row["orchard_advertised"], row["harbor_advertised"],
            ))
            totals["Available"] += row["available"]
            totals["Reserved"] += reserved
            totals["Fulfilled"] += row["sold"] + row["quarantined"]
            totals["Quarantined"] += row["quarantined"]
        self.table.selection_set(selected or ("1",))
        for name, label in self.metrics.items():
            label.configure(text=totals[name])

    def sync(self):
        self.demo.stock(sync=True)
        self.status.set("Orchard and Harbor stock synchronized with the shared pool.")

    def import_csv(self):
        path = filedialog.askopenfilename(title="Import synthetic inventory", filetypes=[("CSV", "*.csv")])
        if path:
            counts = self.demo.import_csv(Path(path))
            self.status.set(f"Imported {counts['imported']} keys. Skipped {counts['duplicates']} duplicates.")

    def reserve(self):
        if self.hold:
            raise ValueError("Fulfill or cancel the current checkout first.")
        product = int(self.table.selection()[0])
        quantity = int(self.quantity.get())
        if not 1 <= quantity <= 500:
            raise ValueError("Enter a quantity from 1 to 500.")
        market = self.market.get()
        hold = self.demo.reserve(market, product, quantity)
        if hold is None:
            raise ValueError("Harbor declined the checkout because stock is unavailable.")
        self.hold = (market, hold)
        self.checkout.set(f"{market} checkout reserved  /  {quantity} item(s)  /  {hold[:8]}")
        self.status.set("Shared availability updated. Sync stock to update both advertised counts.")

    def renew(self):
        if not self.hold or self.hold[0] != "Orchard":
            raise ValueError("Select an Orchard checkout to renew.")
        self.demo.store.renew(self.hold[1])
        self.status.set("Orchard hold verified. An expired hold reacquires available stock.")

    def fulfill(self):
        if not self.hold:
            raise ValueError("Reserve a checkout first.")
        order, items = self.demo.fulfill(*self.hold)
        self.delivery = order, [item["id"] for item in items]
        self.hold = None
        self.checkout.set(f"Last delivery  /  {len(items)} item(s)  /  order {order[:8]}")
        self.status.set("Synthetic fulfillment completed. Key values are hidden.")

    def cancel(self):
        if not self.hold:
            raise ValueError("Reserve a checkout first.")
        market, hold = self.hold
        if market == "Orchard":
            self.demo.store.release(hold)
        else:
            self.demo.store.harbor_cancel(hold)
        self.hold = None
        self.checkout.set("No active checkout")
        self.status.set("Checkout cancelled. Its held stock is available again.")

    def quarantine(self):
        if not self.delivery:
            raise ValueError("Fulfill a checkout before quarantining its delivered keys.")
        if messagebox.askyesno("Quarantine delivered keys", "Permanently quarantine the last delivered keys?"):
            self.demo.store.return_items(*self.delivery)
            self.delivery = None
            self.checkout.set("Last delivery quarantined")
            self.status.set("Quarantined keys are excluded from future allocation.")

    def verify(self):
        report = check_integrity(self.demo.store)
        self.status.set("Inventory integrity checks passed." if report["ok"] else "Inventory integrity checks failed.")

    def snapshot(self):
        snapshot = create_snapshot(self.demo.store, self.demo.directory / "snapshots")
        self.status.set(f"Verified recovery snapshot saved in snapshots/{snapshot.parent.name}.")


def run(directory: Path):
    root = tk.Tk()
    try:
        Manager(root, Demo(directory))
    except (ValueError, sqlite3.Error, OSError) as error:
        messagebox.showerror("MarketplaceVault", f"Could not open the local demo. {type(error).__name__}")
        root.destroy()
        raise SystemExit(1) from None
    root.mainloop()
