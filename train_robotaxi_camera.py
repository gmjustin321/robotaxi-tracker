"""Rebuild the camera-crop robotaxi scorers from robotaxi_labels.json (Dec 27, 2026):
  av_probe.npz     sensor-kit robotaxi (Waymo, Zoox, Avride) vs not: logistic on CLIP ViT-B-32 embeddings,
                   C=4, classes balanced, hand-labeled crops weighted 8x (they are the hard cases);
                   intercept shifted so a 0.9 score means a raw 0.8, which evens out detection with Cybercab
  brand_probe.npz  Waymo / Zoox / Avride among sensor-kit robotaxis: 3-class logistic, C=2, balanced
Run:  python -E -P train_robotaxi_camera.py   (needs the database and the saved crops)
See WAYMO_ZOOX_ACCURACY.md for how the labels were made and how the scorers were tested."""
import os, json
import numpy as np, torch, open_clip
from PIL import Image
from sklearn.linear_model import LogisticRegression
import collector

HERE = os.path.dirname(os.path.abspath(__file__))
lab = json.load(open(os.path.join(HERE, "robotaxi_labels.json")))
hand = {int(k): v for k, v in lab["hand"].items()}
want = sorted(set(lab["robotaxi"]) | set(lab["not_robotaxi"]) | set(hand) | {d for v in lab["brand"].values() for d in v})
db = collector.DB()
paths = dict(db.q("SELECT id, crop_path FROM detections WHERE id = any(%s) AND crop_path IS NOT NULL", (want,)).fetchall())
print(f"{len(paths)} of {len(want)} labeled crops found", flush=True)
model, _, pre = open_clip.create_model_and_transforms("ViT-B-32", pretrained=os.path.join(HERE, "weights", "clip_vitb32_laion2b.bin"))
model.eval()
emb, ok = {}, [d for d in want if d in paths and os.path.exists(os.path.join(collector.DATA, paths[d]))]
for i in range(0, len(ok), 64):
    part = ok[i:i + 64]
    with torch.no_grad():
        e = model.encode_image(torch.stack([pre(Image.open(os.path.join(collector.DATA, paths[d])).convert("RGB")) for d in part]))
        e = e / e.norm(dim=-1, keepdim=True)
    emb.update(zip(part, e.numpy()))

rows = [(d, 1, 1.0) for d in lab["robotaxi"]] + [(d, 0, 1.0) for d in lab["not_robotaxi"]] + \
       [(d, int(v in "WZAO"), 8.0) for d, v in hand.items()]
rows = [r for r in rows if r[0] in emb]
X = np.stack([emb[d] for d, _, _ in rows]); y = np.array([c for _, c, _ in rows]); w = np.array([x for _, _, x in rows])
w[y == 1] *= (y == 0).sum() / (y == 1).sum()
clf = LogisticRegression(C=4.0, max_iter=8000).fit(X, y, sample_weight=w)
SHIFT = np.log(0.9 / 0.1) - np.log(0.8 / 0.2)   # raw 0.8 -> stored 0.9 (see WAYMO_ZOOX_ACCURACY.md)
np.savez(os.path.join(HERE, "av_probe.npz"), coef=clf.coef_[0], intercept=clf.intercept_[0] + SHIFT, mode="camera")
print(f"av_probe.npz: {int(y.sum())} robotaxi and {int(len(y) - y.sum())} other crops")

B = [(d, j) for j, c in enumerate(("waymo", "zoox", "avride")) for d in lab["brand"][c] if d in emb]
br = LogisticRegression(C=2.0, max_iter=8000, class_weight="balanced").fit(np.stack([emb[d] for d, _ in B]), [j for _, j in B])
np.savez(os.path.join(HERE, "brand_probe.npz"), coef=br.coef_, intercept=br.intercept_,
         classes=np.array(["waymo", "zoox", "avride"]), mode="camera")
print("brand_probe.npz:", {c: sum(1 for _, j in B if j == k) for k, c in enumerate(("waymo", "zoox", "avride"))})
