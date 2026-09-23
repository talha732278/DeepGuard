"""
Get the production whole-frame-CNN temporal GRU's per-video val predictions
(checkpoints_video_v2_temporal/best_model.pth on video_features_val.pt),
then compare against the landmark-GRU's val predictions for error overlap
and a learned-fusion test, same protocol as the image FFT experiments.
"""
import numpy as np
import torch
import torch.nn as nn
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score
from sklearn.model_selection import train_test_split

SEED = 42
device = torch.device("cpu")


class TemporalClassifier(nn.Module):
    def __init__(self, input_size=512, hidden_size=128, num_classes=3):
        super().__init__()
        self.gru = nn.GRU(input_size, hidden_size, num_layers=1, batch_first=True)
        self.dropout = nn.Dropout(0.3)
        self.fc = nn.Linear(hidden_size, num_classes)

    def forward(self, x):
        _, h_n = self.gru(x)
        h = self.dropout(h_n.squeeze(0))
        return self.fc(h)


def main():
    val_data = torch.load("video_features_val.pt")
    classes = val_data["classes"]
    cnn_video_keys = val_data["video_keys"]

    model = TemporalClassifier(num_classes=len(classes)).to(device)
    model.load_state_dict(torch.load("checkpoints_video_v2_temporal/best_model.pth", map_location=device))
    model.eval()

    with torch.no_grad():
        probs = torch.softmax(model(val_data["sequences"].to(device)), dim=1).numpy()
    cnn_preds = probs.argmax(axis=1)
    cnn_y = val_data["labels"].numpy()

    landmark = np.load("checkpoints_landmark_gru/val_predictions.npz", allow_pickle=True)
    landmark_video_keys = list(landmark["video_keys"])
    landmark_probs = landmark["probs"]
    landmark_preds = landmark["preds"]
    landmark_y = landmark["y"]

    # Align by video_key (order should already match, but don't assume it).
    cnn_idx_by_key = {k: i for i, k in enumerate(cnn_video_keys)}
    common_keys = [k for k in landmark_video_keys if k in cnn_idx_by_key]
    print(f"CNN val videos: {len(cnn_video_keys)}, landmark val videos: {len(landmark_video_keys)}, "
          f"common: {len(common_keys)}")

    cnn_order = [cnn_idx_by_key[k] for k in common_keys]
    land_order = [landmark_video_keys.index(k) for k in common_keys]

    cnn_probs_a = probs[cnn_order]
    cnn_preds_a = cnn_preds[cnn_order]
    y_a = cnn_y[cnn_order]
    land_probs_a = landmark_probs[land_order]
    land_preds_a = landmark_preds[land_order]
    y_land_a = landmark_y[land_order]
    assert np.array_equal(y_a, y_land_a), "label mismatch after alignment!"

    n = len(common_keys)
    cnn_correct = cnn_preds_a == y_a
    land_correct = land_preds_a == y_a

    print(f"\nCNN temporal-GRU accuracy: {cnn_correct.mean() * 100:.2f}%")
    print(f"Landmark-GRU accuracy:     {land_correct.mean() * 100:.2f}%")

    both_correct = (cnn_correct & land_correct).sum()
    only_cnn = (cnn_correct & ~land_correct).sum()
    only_land = (~cnn_correct & land_correct).sum()
    both_wrong = (~cnn_correct & ~land_correct).sum()
    print(f"\nAgreement breakdown (n={n}):")
    print(f"  both correct:          {both_correct} ({both_correct / n * 100:.1f}%)")
    print(f"  only CNN correct:      {only_cnn} ({only_cnn / n * 100:.1f}%)")
    print(f"  only landmark correct: {only_land} ({only_land / n * 100:.1f}%)  <- what fusion could recover")
    print(f"  both wrong:            {both_wrong} ({both_wrong / n * 100:.1f}%)")

    cnn_wrong_mask = ~cnn_correct
    recoverable = land_correct[cnn_wrong_mask].mean() if cnn_wrong_mask.sum() else 0.0
    print(f"\nOf the {cnn_wrong_mask.sum()} videos the CNN gets WRONG, "
          f"landmark-GRU gets {recoverable * 100:.1f}% of them right.")

    # Learned fusion (multi-class): concat both models' probability vectors,
    # train a logistic regression on a held-out split of these val videos.
    idx = np.arange(n)
    fus_train_idx, fus_test_idx = train_test_split(idx, test_size=0.4, stratify=y_a, random_state=SEED)

    X = np.concatenate([cnn_probs_a, land_probs_a], axis=1)  # [n, 6]
    fusion = LogisticRegression(max_iter=2000)
    fusion.fit(X[fus_train_idx], y_a[fus_train_idx])
    fused_preds = fusion.predict(X[fus_test_idx])
    fused_acc = accuracy_score(y_a[fus_test_idx], fused_preds)

    cnn_only_acc = accuracy_score(y_a[fus_test_idx], cnn_preds_a[fus_test_idx])
    print(f"\nHeld-out fusion-test set: n={len(fus_test_idx)}")
    print(f"CNN alone:      accuracy={cnn_only_acc * 100:.2f}%")
    print(f"Learned fusion: accuracy={fused_acc * 100:.2f}%")
    print(f"Delta accuracy: {(fused_acc - cnn_only_acc) * 100:+.2f} pts")


if __name__ == "__main__":
    main()
