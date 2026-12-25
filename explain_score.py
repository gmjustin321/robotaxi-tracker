"""Draw how two real detections got their AV score -> score_example.png

Usage: .venv\\Scripts\\python.exe -E -P explain_score.py
"""
import os, sys
import numpy as np, torch, open_clip
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("CAMPROBE_DATA", r"D:\camprobe_data")
EXAMPLES = [  # (title, verdict, frame, crop, box in full-res pixels, full-res width)
    ("ATX-1462  W Oltorf St", "Actually: a Waymo (correct)", "frames/2026-12-20/ATX-1462/194019.jpg",
     "crops/2026-12-20/ATX-1462/194019_1.jpg", (921, 463, 1331, 799), 1920),
    ("ATX-186  Ben White Blvd / Woodward St", "Probably an ordinary white SUV (likely wrong; at 50 px even a person can't be sure)",
     "frames/2026-12-20/ATX-186/194030.jpg", "crops/2026-12-20/ATX-186/194030_3.jpg", (970, 189, 1020, 227), 1920),
]
AV = ["a photo of a self-driving car with lidar sensors on the roof", "a robotaxi with a sensor dome on top",
      "an autonomous vehicle covered in cameras and sensors", "a driverless taxi"]
OTHER = ["a photo of an ordinary car", "a police car with a light bar on the roof", "a taxi with a sign on the roof",
         "a car with a roof rack", "a minivan", "a pickup truck", "a van"]

model, _, pre = open_clip.create_model_and_transforms(
    "ViT-B-32", pretrained=os.path.join(HERE, "weights", "clip_vitb32_laion2b.bin"))
model.eval()
z = np.load(os.path.join(HERE, "probe.npz"))
text = torch.tensor(z["text"])

f = lambda s, b=False: ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf" if b else "C:/Windows/Fonts/arial.ttf", s)
ROW, W = 430, 1700
img = Image.new("RGB", (W, 110 + ROW * len(EXAMPLES)), "white")
d = ImageDraw.Draw(img)
d.text((20, 15), "How a vehicle gets its AV score", font=f(30, True), fill="black")
d.text((20, 60), "1. Find the car and measure it (box_w)    2. Cut it out (crop)    "
                 "3. Two checks score the crop    4. Final score = square root of (check A x check B)",
       font=f(18), fill="#444")

for i, (title, verdict, frame, crop, box, fw) in enumerate(EXAMPLES):
    y0 = 110 + i * ROW
    d.line((20, y0, W - 20, y0), fill="#ccc", width=2)
    d.text((20, y0 + 10), title, font=f(22, True), fill="black")
    d.text((20, y0 + 40), verdict, font=f(18), fill="#0a7d32" if "correct" in verdict else "#b3261e")
    # panel 1: full frame with the box
    fr = Image.open(os.path.join(DATA, frame)).convert("RGB")
    s = fr.width / fw
    fr_d = ImageDraw.Draw(fr)
    bx = [v * s for v in box]
    fr_d.rectangle(bx, outline="#ffcc00", width=4)
    th = fr.copy(); th.thumbnail((560, 320)); k = th.width / fr.width
    img.paste(th, (20, y0 + 75))
    bw = box[2] - box[0]
    d.text((20, y0 + 75 + th.height + 8), f"1. Car detector draws the yellow box: box_w = {bw} px "
           f"(of a {fw} px wide image)", font=f(16), fill="black")
    # panel 2: crop
    cr = Image.open(os.path.join(DATA, crop)).convert("RGB")
    raw = cr.size
    cr2 = cr.resize((int(cr.width * 240 / cr.height), 240), Image.NEAREST if cr.height < 120 else Image.BILINEAR)
    if cr2.width > 300:
        cr2 = cr2.resize((300, int(cr2.height * 300 / cr2.width)))
    img.paste(cr2, (610, y0 + 75))
    d.text((610, y0 + 75 + cr2.height + 8), f"2. Crop: {raw[0]} x {raw[1]} px (enlarged)", font=f(16), fill="black")
    # panel 3: scores
    with torch.no_grad():
        e = model.encode_image(pre(cr).unsqueeze(0)); e = e / e.norm(dim=-1, keepdim=True)
        p = (100 * e @ text.T).softmax(dim=-1)[0].numpy()
    zs = float(p[:len(AV)].sum())
    probe = float(1 / (1 + np.exp(-(e.numpy()[0] @ z["coef"] + float(z["intercept"])))))
    final = (zs * probe) ** 0.5
    x0 = 940
    d.text((x0, y0 + 75), "3A. Zero-shot check: which description fits best?", font=f(17, True), fill="black")
    order = np.argsort(-p)[:4]
    for j, idx in enumerate(order):
        lab = (AV + OTHER)[idx]; is_av = idx < len(AV)
        yy = y0 + 105 + j * 26
        d.rectangle((x0, yy, x0 + int(220 * p[idx]), yy + 18), fill="#2a6fdb" if is_av else "#9aa0a6")
        d.text((x0 + 228, yy), f"{p[idx]*100:4.1f}%  {lab}", font=f(15), fill="black")
    d.text((x0, y0 + 212), f"AV descriptions add up to {zs:.2f}  (blue = AV, grey = not AV)", font=f(16), fill="black")
    d.text((x0, y0 + 250), "3B. Trained classifier (180 reference photos):", font=f(17, True), fill="black")
    d.rectangle((x0, y0 + 280, x0 + int(220 * probe), y0 + 298), fill="#2a6fdb")
    d.text((x0 + 228, y0 + 280), f"{probe:.2f}", font=f(16), fill="black")
    d.text((x0, y0 + 325), f"4. Final av_score = sqrt({zs:.2f} x {probe:.2f}) = {final:.2f}", font=f(22, True), fill="black")
    print(title, f"zs={zs:.3f} probe={probe:.3f} final={final:.3f}")

out = os.path.join(HERE, "score_example.png")
img.save(out)
print("saved", out)
