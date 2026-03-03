import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    # SQL Server
    SQL_SERVER_DRIVER = os.getenv('SQL_SERVER_DRIVER', '{ODBC Driver 17 for SQL Server}')
    SQL_SERVER_HOST = os.getenv('SQL_SERVER_HOST', 'localhost')
    SQL_SERVER_USER = os.getenv('SQL_SERVER_USER', 'sa')
    SQL_SERVER_PASSWORD = os.getenv('SQL_SERVER_PASSWORD', 'arte171721')
    SQL_SERVER_DATABASE = os.getenv('SQL_SERVER_DATABASE', 'DMD_TESTE')

    # SQLite local
    SQLITE_DB = 'database/coleta.db'

    # Upload
    UPLOAD_FOLDER = 'uploads'