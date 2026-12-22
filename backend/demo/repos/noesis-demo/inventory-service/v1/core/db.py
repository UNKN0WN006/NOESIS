import sqlite3

from core.config import settings


def get_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(settings.database_path)
    connection.row_factory = sqlite3.Row
    return connection


def fetch_one(sql: str, params: tuple = ()):
    cursor = get_connection().cursor()
    cursor.execute(sql, params)
    return cursor.fetchone()


def fetch_all(sql: str, params: tuple = ()):
    cursor = get_connection().cursor()
    cursor.execute(sql, params)
    return cursor.fetchall()


def execute(sql: str, params: tuple = ()) -> int:
    connection = get_connection()
    cursor = connection.cursor()
    cursor.execute(sql, params)
    connection.commit()
    return cursor.lastrowid
