package main

import (
	"database/sql"
	"os"
)

func main() {
	db, _ := sql.Open("sqlite3", os.Getenv("DATABASE_PATH"))
	db.Exec("DELETE FROM items")
}
