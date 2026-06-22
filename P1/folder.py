import zipfile
import fitz

zip_path=r"C:\Users\haris\OneDrive\Desktop\Regulatory intelligence\faers_xml_2026q1.zip"

with zipfile.ZipFile(zip_path,"r") as z:
    for filename in z.namelist():
        if filename.endswith(".xml"):
            with z.open(filename) as f:
                text=f.read().decode("utf-8",errors="ignore")
                if "aspirin" in text.lower():
                    print("found in",filename)
        elif filename.endswith(".pdf"):
            with z.open(filename) as f:
                pdf_bytes=f.read()
                pdf=fitz.open(stream=pdf_bytes,filetype="pdf")
                text=""
                for page in pdf:
                    text+=page.get_text()
                    
                if "aspirin" in text.lower():
                    print("found",filename)