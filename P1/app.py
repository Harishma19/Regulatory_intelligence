from fastapi import FastAPI
from pymongo import MongoClient
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

client = MongoClient("mongodb://localhost:27017/")
db = client["regulatory_intelligence"]
findings = db["findings"]

@app.get("/findings")
def get_findings():

    data = []

    for doc in findings.find():

        doc["_id"] = str(doc["_id"])

        data.append(doc)

    return data

@app.get("/crawl-summary")
def crawl_summary():

    pipeline = [
        {
            "$group": {
                "_id": "$crawl_id",
                "findings": {"$sum": 1}
            }
        },
        {
            "$sort": {
                "_id": -1
            }
        }
    ]

    results = list(findings.aggregate(pipeline))

    return [
        {
            "crawl_id": item["_id"],
            "findings": item["findings"]
        }
        for item in results
    ]
