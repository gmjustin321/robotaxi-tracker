"""Train the Cybercab scorer on real traffic-camera crops (replaces the one trained on 41 press photos).

    python -E -P train_cybercab_camera.py          reads cybercab_labels.json, writes cybercab_probe.npz

Why: the first scorer learned from prototype and press photos, so real Cybercabs on our cameras (small, angled,
compressed) mostly scored 0.5-0.9 and were never counted. Hand-checked test (Dec 2026, crops the new scorer never
trained on): at the 0.9 cutoff it found ~84% of Cybercab sightings vs ~9% before, with no false matches in the
test set. Score = logistic probe on the same CLIP image embedding the collector already computes (no text check).
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import collector  # noqa: E402
import numpy as np, torch, open_clip  # noqa: E402
from PIL import Image  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402

lab = json.load(open(os.path.join(HERE, "cybercab_labels.json"), encoding="utf-8"))
want = {i: 1 for i in lab["cybercab"]} | {i: 0 for i in lab["not_cybercab"]}
db = collector.DB()
rows = db.q("SELECT id, crop_path FROM detections WHERE id = ANY(%s) AND crop_path IS NOT NULL", (list(want),)).fetchall()
rows = [(i, os.path.join(collector.DATA, p)) for i, p in rows if os.path.exists(os.path.join(collector.DATA, p))]
print(f"{len(rows)} of {len(want)} labeled crops found")
model, _, pre = open_clip.create_model_and_transforms("ViT-B-32", pretrained=os.path.join(HERE, "weights", "clip_vitb32_laion2b.bin"))
model.eval()
E = []
with torch.no_grad():
    for k in range(0, len(rows), 64):
        e = model.encode_image(torch.stack([pre(Image.open(p).convert("RGB")) for _, p in rows[k:k + 64]]))
        E.append((e / e.norm(dim=-1, keepdim=True)).numpy())
E = np.concatenate(E); y = np.array([want[i] for i, _ in rows])
clf = LogisticRegression(C=8.0, max_iter=5000, class_weight="balanced").fit(E, y)
np.savez(os.path.join(HERE, "cybercab_probe.npz"), coef=clf.coef_[0], intercept=clf.intercept_[0], mode="camera")
print(f"trained on {y.sum()} Cybercab and {(y == 0).sum()} other crops -> cybercab_probe.npz (mode=camera)")
