from pymongo import MongoClient
client=MongoClient("mongodb://localhost:27017/")
print("connected to mongoDB!")
db=client["regulatory_intelligence"]
findings=db["findings"]
result=findings.insert_one({
    "keyword":"ocean",
    "tag":"p",
    "description":"Ocean pollution is increasing"

})
print(result.inserted_id)