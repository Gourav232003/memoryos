"""Domain errors, translated to HTTP responses in one place."""


class AppError(Exception):
    status = 400

    def __init__(self, message: str, **extra):
        super().__init__(message)
        self.message = message
        self.extra = extra


class NotFound(AppError):
    status = 404


class Conflict(AppError):
    status = 409


class Unauthorised(AppError):
    status = 401


class InvalidFile(AppError):
    status = 422


class TooLarge(AppError):
    status = 413


class TooManyRequests(AppError):
    status = 429


class ProviderError(AppError):
    status = 502
