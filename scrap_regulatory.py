from bs4 import BeautifulSoup
import sqlite3
conn=sqlite3.connect("regulations.db")
cur=conn.cursor()
with open("regulatory.html","r",encoding="utf-8") as file:
    html=file.read()
soup=BeautifulSoup(html,"html.parser")

regulations= soup.find_all("div",class_="regulation")
for reg in regulations:
    title=reg.find("h2",class_="title").text.strip()
    date= reg.find("p",class_="date").text.strip()
    country=reg.find("p",class_="country").text.strip()
    category = reg.find("p",class_="category").text.strip()


    cur.execute("""
    INSERT INTO regulations
    (title,date,country,category)
    VALUES (?,?,?,?)
    """,
    (title,date,country,category))
conn.commit()
conn.close()