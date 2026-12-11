from dotenv import load_dotenv
import os

load_dotenv()

url = os.getenv("DBI_URL")
print(url)