from django.db import close_old_connections


def database_connection():
    close_old_connections()
    try:
        yield
    finally:
        close_old_connections()