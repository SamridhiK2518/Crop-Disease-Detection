"""Flask web app for crop disease detection.

Run:
    python app.py
Then open http://127.0.0.1:5000
"""
import time 
import io
import json
import os

import numpy as np
from flask import Flask, jsonify, render_template, request
from PIL import Image, UnidentifiedImageError
import tensorflow as tf

from disease_info import get_info

MODEL_PATH = os.path.join("model", "crop_model.keras")
CLASSES_PATH = os.path.join("model", "class_names.json")
IMG_SIZE = (128, 128)
CONFIDENCE_THRESHOLD = 0.50
ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB upload limit

model = None
class_names = []


def load_model():
    """Load and validate the trained CNN once at startup."""
    global model, class_names

    if not os.path.exists(MODEL_PATH):
        print("WARNING: Trained model not found. Run train_model.py first.")
        return
    if not os.path.exists(CLASSES_PATH):
        print("WARNING: Class names file not found. Run train_model.py first.")
        return

    # Use a single thread for each operation to keep memory and CPU use low.
    tf.config.threading.set_intra_op_parallelism_threads(1)
    tf.config.threading.set_inter_op_parallelism_threads(1)

    loaded_model = tf.keras.models.load_model(MODEL_PATH)
    with open(CLASSES_PATH, encoding="utf-8") as f:
        loaded_classes = json.load(f)

    if not isinstance(loaded_classes, list) or not loaded_classes:
        raise ValueError("class_names.json must contain a non-empty list of class names")

    model = loaded_model
    class_names = loaded_classes

    # Validate that the model and class list describe the same number of outputs.
    output_shape = model.output_shape
    if isinstance(output_shape, (tuple, list)):
        output_units = output_shape[-1]
        if isinstance(output_units, int) and output_units != len(class_names):
            raise ValueError(
                f"Model outputs {output_units} classes, but class_names.json contains "
                f"{len(class_names)} names"
            )

    print(f"Model loaded with {len(class_names)} classes.")


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


@app.route("/")
def index():
    return render_template("index.html", model_ready=model is not None)


@app.route("/predict", methods=["POST"])
def predict():
    if model is None:
        return jsonify({"error": "Model is not trained yet. Run train_model.py first."}), 503

    file = request.files.get("image")
    if file is None or file.filename == "":
        return jsonify({"error": "Please choose an image."}), 400
    if not allowed_file(file.filename):
        return jsonify({"error": "Only JPG, PNG or WEBP images are allowed."}), 400

    try:
        img = Image.open(io.BytesIO(file.read())).convert("RGB").resize(IMG_SIZE)
    except (UnidentifiedImageError, OSError):
        return jsonify({"error": "That file is not a valid image."}), 400

    start_time = time.time()

    arr = np.asarray(img, dtype=np.float32)[np.newaxis, ...]

    predictions = model(arr, training=False)
    probs = predictions.numpy()[0]

    print(f"Prediction time: {time.time() - start_time:.2f} seconds")

    top_idx = probs.argsort()[::-1][:3]
    top3 = []
    for i in top_idx:
        info = get_info(class_names[i])
        top3.append(
            {
                "label": f"{info['crop']} - {info['disease']}",
                "confidence": round(float(probs[i]) * 100, 2),
            }
        )

    best = get_info(class_names[top_idx[0]])
    best_conf = float(probs[top_idx[0]])

    return jsonify(
        {
            "crop": best["crop"],
            "disease": best["disease"],
            "is_healthy": best["is_healthy"],
            "confidence": round(best_conf * 100, 2),
            "low_confidence": best_conf < CONFIDENCE_THRESHOLD,
            "description": best["description"],
            "treatment": best["treatment"],
            "prevention": best["prevention"],
            "top3": top3,
        }
    )


@app.errorhandler(413)
def too_large(_):
    return jsonify({"error": "Image is too large. Maximum size is 5 MB."}), 413

load_model()

if __name__ == "__main__":
    app.run(debug=False)