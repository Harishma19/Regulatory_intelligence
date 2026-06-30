import feedparser
from datetime import datetime


def rss_agent(feed_url, keywords):

    print("Checking RSS:", feed_url)

    feed = feedparser.parse(feed_url)


    findings = []


    for item in feed.entries:

        title = item.get("title","")

        summary = item.get(
            "summary",
            ""
        )

        content = title + " " + summary


        for keyword in keywords:

            if keyword.lower() in content.lower():

                findings.append({

                    "source":"rss",

                    "title":title,

                    "url":item.link,

                    "keyword":keyword,

                    "timestamp":
                    datetime.now()

                })


    return findings