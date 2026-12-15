# Quick start

Install Python 3.12 and follow the platform commands in the [README](../README.md). The CLI scenario runs without a display and prints the result of each verified workflow. For this run it creates a temporary vault, a random local master key, and synthetic stock. Pass `scenario --data-dir <new-directory>` to inspect the generated database and recovery snapshot afterward. The directory must be new.

## Try the Inventory Manager

1. Start `desktop` with the virtual environment’s interpreter. The local workspace starts with five synthetic keys for each of three products.
2. Choose **Import CSV** and open [examples/inventory.csv](../examples/inventory.csv). Import it twice to see how duplicate rows are handled.
3. Select **Sync stock**. Both simulated marketplace stock columns reflect the same available pool.
4. Select a product, choose **Orchard**, and **Reserve** one item. Shared availability falls immediately. Both advertised columns retain their previous counts until the next sync.
5. Choose **Fulfill**. The sold count increases while key values stay hidden. Choose **Quarantine delivered** to permanently exclude the last delivered batch from reuse.
6. Run **Verify inventory** and **Create recovery snapshot**. The snapshot is checked before the app reports success.

![Inventory Manager after a synthetic Orchard fulfillment, with advertised values waiting for the next sync](assets/synthetic-fulfillment.jpg)

Orchard holds expire after 30 seconds. **Refresh** updates the availability display. **Renew** on an expired Orchard checkout tries to reacquire the entire allocation. An Orchard renewal while the hold is still active leaves its original deadline in place. Harbor uses a 120-second checkout window. After that deadline its stock stays held until **Cancel**.

The desktop workspace defaults to `.demo/desktop` under the checkout. To start again with fresh data, use `desktop --data-dir <new-directory>`. The desktop resumes the most recent open checkout when reopened and displays one checkout at a time. Tk is included in standard Windows Python installations when Tcl/Tk support is enabled. Other platforms require working Tk bindings and a graphical session.
