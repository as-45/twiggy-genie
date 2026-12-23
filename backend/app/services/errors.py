class ServiceError(Exception):
    """A rule said no. Every refusal has a short CODE (for code and tests)
    and a MESSAGE (for the LLM and the user)."""

    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def to_dict(self) -> dict:
        return {"ok": False, "code": self.code, "message": self.message, **self.details}


# Which HTTP status each code becomes in the REST API.
HTTP_STATUS = {
    "NOT_FOUND": 404,
    "NOT_IN_CART": 404,
    "ORDER_NOT_FOUND": 404,
    "INVALID_QUANTITY": 422,
    "CONFIRMATION_REQUIRED": 422,
}


def http_status(code: str) -> int:
    return HTTP_STATUS.get(code, 409)  # 409 = "conflicts with a rule or the current state"