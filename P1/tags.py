from bs4 import BeautifulSoup

def extract_tags(soup):

    tags = [
        "h1",
        "h2",
        "h3",
        "a",
        "div",
        "img"
    ]

    result = {}

    for tag in tags:

        elements = soup.find_all(tag)

        result[tag] = len(elements)

    with open("tags.txt","a") as file:
        file.write(str(result))
        file.write("\n")

