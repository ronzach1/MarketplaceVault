from dataclasses import dataclass

SQL_INTEGER_MAX = 2**63 - 1


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **fields):
        super().__init__(message)
        self.status = status
        self.body = {"code": code, "message": message, **fields}


@dataclass(frozen=True)
class ReservationLine:
    product_id: int
    quantity: int

    def __post_init__(self):
        if any(type(value) is not int or not 1 <= value <= SQL_INTEGER_MAX
               for value in (self.product_id, self.quantity)):
            raise ValueError("Product ID and quantity must be positive integers")


@dataclass(frozen=True)
class OrderRequest:
    reservation_id: str
    orchard_order_id: int

    def __post_init__(self):
        if type(self.orchard_order_id) is not int or not 1 <= self.orchard_order_id <= SQL_INTEGER_MAX:
            raise ValueError("Order ID must be a positive integer")
