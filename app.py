import os
import base64
import json
import subprocess
import sys
import shutil
from flask import Flask, render_template, request, jsonify
from dotenv import load_dotenv
from openai import OpenAI
from PIL import Image
import io

load_dotenv()

app = Flask(__name__)
client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

UPLOAD_DIR = os.path.join(os.path.dirname(__file__), "temp_uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

PROMPT = """You are an expert clothing reseller assistant. Analyze this clothing item from the provided photos and provide:

1. Item name and type
2. Brand (if visible)
3. Condition assessment (Excellent/Good/Fair/Poor)
4. Key features including: color, size (if visible on tag), department (Men/Women/Kids/Unisex), style, material
5. Suggested listing title (for eBay — max 80 characters)
6. Suggested selling price range in USD based on typical resale market values
7. Best platform to sell on (eBay, Depop, Vinted, Poshmark, Facebook Marketplace)
8. A ready-to-post listing description (2-3 sentences, catchy and accurate)

Respond in JSON format with these exact keys:
{
  "item_name": "",
  "brand": "",
  "condition": "",
  "color": "",
  "size": "",
  "department": "",
  "item_type": "",
  "features": [],
  "listing_title": "",
  "price_low": 0,
  "price_high": 0,
  "best_platform": "",
  "listing_description": ""
}"""


def encode_image(file):
    img = Image.open(file)
    if img.mode != "RGB":
        img = img.convert("RGB")
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG")
    return base64.b64encode(buffer.getvalue()).decode()


def save_images(files):
    # Clear old uploads
    shutil.rmtree(UPLOAD_DIR, ignore_errors=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    paths = []
    for i, file in enumerate(files):
        if file.filename == "":
            continue
        img = Image.open(file)
        if img.mode != "RGB":
            img = img.convert("RGB")
        path = os.path.join(UPLOAD_DIR, f"photo_{i}.jpg")
        img.save(path, format="JPEG")
        paths.append(path)
    return paths


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/analyze", methods=["POST"])
def analyze():
    files = request.files.getlist("images")
    if not files or all(f.filename == "" for f in files):
        return jsonify({"error": "No images uploaded"}), 400

    try:
        content = [{"type": "text", "text": PROMPT}]
        valid_files = [f for f in files if f.filename != ""]

        for file in valid_files:
            file.seek(0)
            img_b64 = encode_image(file)
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}
            })

        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": content}],
            response_format={"type": "json_object"},
            max_tokens=1000,
        )

        result = json.loads(response.choices[0].message.content)

        # Save photos to disk for eBay upload
        for file in valid_files:
            file.seek(0)
        photo_paths = save_images(valid_files)
        result["photo_paths"] = photo_paths

        return jsonify(result)

    except json.JSONDecodeError:
        return jsonify({"error": "Could not parse AI response. Try again."}), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/list-on-ebay", methods=["POST"])
def list_on_ebay():
    listing = request.get_json()
    if not listing:
        return jsonify({"error": "No listing data"}), 400
    try:
        script_path = os.path.join(os.path.dirname(__file__), "ebay_lister.py")
        subprocess.Popen(
            [sys.executable, script_path, json.dumps(listing)],
            creationflags=subprocess.CREATE_NEW_CONSOLE if sys.platform == "win32" else 0,
        )
        return jsonify({"status": "launched"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(debug=True)
