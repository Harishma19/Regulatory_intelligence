import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin,urlparse
import urllib.robotparser
from datetime import datetime
import re
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError
from datetime import datetime
import hashlib

crawl_id = datetime.now().strftime("%Y%m%d_%H%M%S")

client=MongoClient("mongodb://localhost:27017/")
db=client["regulatory_intelligence"]
findings=db["findings"]

findings.create_index(
    [
        ("searched_url", 1),
        ("content_hash",1)
    ],
    unique=True
)

def normalise(text):
    return re.sub(r'\s+', ' ', text).strip().lower()
#robot agent
def robot_agent(base_url):
    rp=urllib.robotparser.RobotFileParser()
    rp.set_url(base_url + "/robots.txt")
    try:
        rp.read()
        return rp
    except:
        print("Could not read robots.txt")
        return None

    
'''
#store agent 
def storage_agent(filename, data):

    with open( filename,"a",encoding="utf-8") as file:

        file.write(data + "\n")

#tag agent 
def tag_agent(soup, current_url):

    tags = [
        "h1",
        "h2",
        "h3",
        "a",
        "div",
        "img",
        "p"
    ]

    report = f"\nURL: {current_url}\n"

    for tag in tags:

        count = len(soup.find_all(tag))

        report += f"{tag}: {count}\n"

    storage_agent("tags.txt", report)
'''
#search agent
from datetime import datetime


def search_agent(soup, keyword_input, current_url,start_url,parent_url,crawl_id):

    keywords = [k.strip().lower() for k in keyword_input.split(",") if k.strip()]

    if not keywords:
        print("No valid keywords provided.")
        return

    logged_tags = set()

    
    for string_node in soup.find_all(string=True):
       
        node_text_lower = string_node.lower()

       
        for keyword in keywords:
            if keyword in node_text_lower:
                parent_tag = string_node.parent

                
                if parent_tag and parent_tag not in logged_tags:
                    logged_tags.add(parent_tag)


                    tag_text = parent_tag.get_text(" ", strip=True)
                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                    try:
                        existing = findings.find_one({
                        "searched_url": current_url,
                        "tag": parent_tag.name,
                        
                        })
                        content_hash = hashlib.md5(normalise(tag_text).encode("utf-8")).hexdigest()

                        if existing:
                            if existing["content_hash"] == content_hash:
                                findings.update_one(
                                    {"_id": existing["_id"]},
                                    {"$set": {"description": tag_text, "content_hash": content_hash,
                                    "status": "unchanged", "timestamp": timestamp,
                                    "crawl_id": crawl_id}})
                            else:
                                findings.update_one(
                                    {"_id": existing["_id"]},
                                    {"$set": {"description": tag_text, "content_hash": content_hash,
                                    "status": "updated", "timestamp": timestamp,
                                    "crawl_id": crawl_id}})
                        else:
                            status = "new"

                            findings.insert_one({
                            "crawl_id": crawl_id,

                            "timestamp": timestamp,

                            "keyword": keyword,

                            "source": "html",

                            "source_url": start_url,

                            "searched_url": current_url,

                            "parent_url": parent_url,
                            "tag": parent_tag.name,

                            "table_no": None,

                            "row_no": None,

                            "description": tag_text,

                            "content_hash": content_hash,
                            "status":"new"
                             })  
                    except DuplicateKeyError:
                        pass

                    print(f"\n[MATCH FOUND] Keyword: '{keyword}'")
                    print(f"Tag: <{parent_tag.name}>")

                    '''result = (
                        f"\nTimestamp: {timestamp} | "
                        f"URL: {current_url} | "
                        f"Matched Keyword: {keyword} | "
                        f"Tag: <{parent_tag.name}> | "
                        f"Content:\n{tag_text} | "
                        f"{'-'*60}\n"
                    )

  
                    result = (
                        f"{timestamp} | "
                        f"{current_url} | "
                        f"{keyword} | "
                        f"<{parent_tag.name}> | "
                        f"\n{tag_text}\n"
                    )'''

   
                    

               
                break

#link agent
def link_agent(soup,current_url,base_domain):
    urls=[]
    links=soup.find_all("a")
    for link in links:
        href=link.get("href")
        if not href:
            continue
        full_url=urljoin(current_url,href)

        parsed=urlparse(full_url)
        if( parsed.scheme in ["http","https"]):
            if parsed.netloc==base_domain or parsed.netloc.endswith("." + base_domain):
                clean_url = full_url.split("#")[0].rstrip("/")
                if clean_url:
                    urls.append(clean_url)
    return urls

def table_agent(soup, keyword_ip, current_url,start_url,parent_url,crawl_id):
    keyword=[k.strip().lower() for k in keyword_ip.split(",") if k.strip()]
    tables=soup.find_all("table")
    if not tables:
        return 
    
    for table_id,table in enumerate(tables,1):
        
        rows=table.find_all("tr")
        if not rows:
            continue
        headers=[th.get_text(" ",strip=True) for th in table.find_all("th")]
        for row_no,row in enumerate(rows):
            cells =row.find_all("td")
            if not cells:
                continue
            cell_data=[td.get_text(" ",strip=True) for td in cells]
            if headers and len(headers) ==len(cell_data):
                row_str="|".join(
                    f"{headers[i]}: {cell_data[i]}" for i in range(len(cell_data))
                )
            else:
                row_str = " | ".join(cell_data)
        
                try:
                    content_hash = hashlib.md5(normalise(row_str).encode("utf-8")).hexdigest()
                    for kw in keyword:
                        if kw in row_str.lower():
                            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                            findings.insert_one({
                            "crawl_id": crawl_id,

                            "timestamp": timestamp,

                            "keyword": kw,

                            "source": "table",

                            "source_url": start_url,

                            "searched_url": current_url,

                            "parent_url": parent_url,
                            "tag": "table",

                            "table_no": table_id,

                            "row_no": row_no,

                            "description": row_str,

                            "content_hash": content_hash
                        })  
                    print("[NEW FINDING STORED]")
                except DuplicateKeyError:
                    print("[DUPLICATE SKIPPED]")


                

#crawler 
def crawler_agent(start_url,keyword):
    parsed=urlparse(start_url)
    base_domain=parsed.netloc
    base_url=(parsed.scheme+"://"+parsed.netloc)

    rp=robot_agent(base_url)
    
        
    visited =set()
    queue=[(start_url,None)]
    session = requests.Session()
    session.headers.update({"User-Agent": "..."})

    while queue:

        current_url, parent_url = queue.pop(0)
        current_url = current_url.rstrip("/")
        queued=set()

        if current_url in visited:
            continue

        if rp and not rp.can_fetch(
            "*",
            current_url
        ):

            print(
                "Blocked:",
                current_url
            )
           

            continue

        visited.add(
            current_url
        )

        print(
            "\nVisiting:",
            current_url
        )
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        l=f"{current_url}----{timestamp}"


        

        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RegulatoryIntelBot/1.0"
            }
            response = session.get(current_url, timeout=(5, 15))
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")

        except Exception as e:
            print(f"Error accessing {current_url}: {e}")
            continue

        
        search_agent(
        soup,
        keyword,
        current_url,
        start_url,
        parent_url,
        crawl_id
        )

        new_links = link_agent(
            soup,
            current_url,
            base_domain
        )
        table_agent(soup,
        keyword,
        current_url,
        start_url,
        parent_url,
        crawl_id)

        for link in new_links:
            queued=set()

            if (
                link not in visited
                and link not in queue
            ):
                queued.add(link)

                queue.append(
                    (link,current_url)
                )




website = input("Enter website URL: ").strip()

keyword = input("Enter keyword: ")

if not website.startswith(("http://", "https://")):
    website = "https://" + website
crawler_agent(
    website,
    keyword
)

print("\nFinished")