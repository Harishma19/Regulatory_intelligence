from bs4 import BeautifulSoup
import requests
file_path=r"C:\Users\haris\OneDrive\Desktop\Regulatory intelligence\mypage.html"
with open(file_path,"r") as file:
    soup=BeautifulSoup(file,"html.parser")
# res =requests.get('file:///C:/Users/haris/OneDrive/Desktop/Regulatory%20intelligence/mypage.html')
#soup =BeautifulSoup(res.content,'html.parser')
print(soup.title.text)
tag=soup.find_all()
print(tag)
'''
for headings in soup.find_all(['h1','h2']):
    print(headings.text)
links= soup.find_all('a')
for link in links[:10]:
    print(link.get('href'))
print(links[:1])
l=soup.select('a')
for i in l[:3]:
    print(i.text)
images=soup.find_all('img')
for img in images:
    print(img.get('src'))
'''
