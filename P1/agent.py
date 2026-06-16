import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import urllib.robotparser

def robot_agent(base_url):
    rp=urllib.robotparser.RobotFileParser()
    rp.set_url(base_url + "/robots.txt")
    rp.read()
    return rp

def storage_agent(filename, data):

    with open(
        filename,
        "a",
    ) as file:

        file.write(data + "\n")



def tag_agent(soup, current_url):

    tags = [
        "h1",
        "h2",
        "h3",
        "a",
        "div",
        "img"
    ]

    report = f"\nURL: {current_url}\n"

    for tag in tags:

        count = len(
            soup.find_all(tag)
        )

        report += f"{tag}: {count}\n"


    storage_agent(
        "tags.txt",
        report
    )



def search_agent(
    soup,
    author_to_find,
    current_url
):

    quotes = soup.find_all(
        "div",
        class_="quote"
    )

    found = False

    for quote in quotes:

        content = quote.find(
            "span",
            class_="text"
        ).get_text(
            strip=True
        )

        author = quote.find(
            "small",
            class_="author"
        ).get_text(
            strip=True
        )

        if (
            author.lower()
            ==
            author_to_find.lower()
        ):

            found = True

            result = (
                f"\nAUTHOR FOUND\n"
                f"URL: {current_url}\n"
                f"Author: {author}\n"
                f"Quote: {content}\n"
                + "-" * 40
            )

            storage_agent(
                "results.txt",
                result
            )

            print(
                "\nAUTHOR FOUND!"
            )

    return found



def crawler_agent(
    start_url,
    author_to_find
):

    visited = set()

    queue = [start_url]

    while queue:

        current_url = (
            queue.pop(0)
            .rstrip("/")
        )
        rp=robot_agent("https://quotes.toscrape.com")
        allowed =rp.can_fetch("*",current_url)
        if allowed==False:
            print("blocked")
            continue

        if current_url in visited:
            continue

        visited.add(current_url)

        print(
            "\nVisiting:",
            current_url
        )

        storage_agent(
            "links.txt",
            current_url
        )

        response = requests.get(
            current_url
        )

        soup = BeautifulSoup(
            response.text,
            "html.parser"
        )

        tag_agent(
            soup,
            current_url
        )

        search_agent(
            soup,
            author_to_find,
            current_url
        )

        next_link = soup.find(
            "li",
            class_="next"
        )

        if next_link:

            href = next_link.a[
                "href"
            ]

            full_url = (
                urljoin(
                    current_url,
                    href
                )
                .rstrip("/")
            )

            if (
                full_url not in visited
                and full_url not in queue
            ):

                queue.append(
                    full_url
                )



author = input(
    "Enter Author Name: "
)

crawler_agent(
    "https://quotes.toscrape.com",
    author
)

print("\nFinished.")