import requests 
from bs4 import BeautifulSoup
from urllib.parse import urljoin

url="https://quotes.toscrape.com"


author_to_find = input(
    "Enter author name: "
).strip().lower()

visited=set()
queue=[url]
while queue:
    current_url=queue.pop(0).rstrip("/")
    if current_url in visited :
        continue
    visited.add(current_url)
    print("\nvisiting :",current_url)

    response =requests.get(current_url)
    soup=BeautifulSoup(response.text,"html.parser")
    quotes=soup.find_all("div",class_="quote")
    print("Quotes found :",len(quotes))

    for quote in quotes:
        #content=quote.find("span",class_="text").get_text(strip=True)
        author=quote.find("small",class_="author").get_text(strip=True)
        #print(content)
        print(author)
    tags = [
        "h1",
        "h2",
        "h3",
        "a",
        "div",
        "img"
    ]

    with open("tags.txt","a",) as file:

        file.write(
            f"\nURL: {current_url}\n"
        )

        for tag in tags:

            count = len(
                soup.find_all(tag)
            )

            file.write(
                f"{tag}: {count}\n"
            )


    next_link = soup.find("li",class_="next")
    if next_link:
        href = next_link.a["href"]
        full_url=urljoin(current_url,href).rstrip("/")
        if full_url not in visited and full_url not in queue :
            if "/page/" in full_url:
               queue.append(full_url)  


     
