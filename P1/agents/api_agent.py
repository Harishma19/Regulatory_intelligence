import requests
from datetime import datetime



def api_agent(
    api_url,
    keywords
):

    response = requests.get(
        api_url,
        timeout=20
    )


    data=response.json()


    text=str(data)


    results=[]


    for keyword in keywords:


        if keyword.lower() in text.lower():


            results.append({

            "source":"API",

            "keyword":keyword,

            "data":data,

            "time":datetime.now()

            })


    return results