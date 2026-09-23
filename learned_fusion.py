"""
Learned fusion: train a small classifier on [cnn_prob_real, fft_prob_real]
to predict correctness, instead of a fixed-weight average. Splits the val
set itself into a fusion-train/fusion-test portion (never touching the
images either sub-model was actually trained on) so this is still a fair,
held-out comparison against the CNN-alone baseline.
"""
import json

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler

FFT_PATH = "checkpoints/image_fft_features.npz"
CNN_PATH = "checkpoints/image_cnn_val_predictions.npz"
SPLIT_PATH = "checkpoints/image_model_split.json"
SEED = 42


def main():
    fft = np.load(FFT_PATH)
    cnn = np.load(CNN_PATH)
    split = json.load(open(SPLIT_PATH))
    classes = split["classes"]
    real_idx = classes.index("real")

    train_X, train_y = fft["train_X"], fft["train_y"]
    val_X, val_y = fft["val_X"], fft["val_y"]

    scaler = StandardScaler()
    train_Xs = scaler.fit_transform(train_X)
    val_Xs = scaler.transform(val_X)

    mlp = MLPClassifier(hidden_layer_sizes=(64, 32), max_iter=500, early_stopping=True, random_state=SEED)
    mlp.fit(train_Xs, train_y)
    fft_probs_real = mlp.predict_proba(val_Xs)[:, real_idx]
    cnn_probs_real = cnn["probs_real"]
    is_real = (val_y == real_idx).astype(int)

    # Split the val set: fusion-train (60%) / fusion-test (40%), stratified.
    idx = np.arange(len(val_y))
    fus_train_idx, fus_test_idx = train_test_split(
        idx, test_size=0.4, stratify=is_real, random_state=SEED
    )

    def make_features(i):
        c = cnn_probs_real[i]
        f = fft_probs_real[i]
        # confidence + raw probs, let the fusion model learn the weighting
        return np.column_stack([c, f, np.abs(c - 0.5)])

    Xf_train = make_features(fus_train_idx)
    yf_train = is_real[fus_train_idx]
    Xf_test = make_features(fus_test_idx)
    yf_test = is_real[fus_test_idx]

    fusion = LogisticRegression(max_iter=2000)
    fusion.fit(Xf_train, yf_train)
    fused_probs = fusion.predict_proba(Xf_test)[:, 1]
    fused_preds = (fused_probs >= 0.5).astype(int)

    cnn_only_preds = (cnn_probs_real[fus_test_idx] >= 0.5).astype(int)

    fused_acc = accuracy_score(yf_test, fused_preds)
    fused_auc = roc_auc_score(yf_test, fused_probs)
    cnn_acc = accuracy_score(yf_test, cnn_only_preds)
    cnn_auc = roc_auc_score(yf_test, cnn_probs_real[fus_test_idx])

    print(f"Held-out fusion-test set: n={len(fus_test_idx)}")
    print(f"CNN alone:        accuracy={cnn_acc * 100:.2f}%  ROC-AUC={cnn_auc:.4f}")
    print(f"Learned fusion:   accuracy={fused_acc * 100:.2f}%  ROC-AUC={fused_auc:.4f}")
    print(f"\nFusion model coefficients (cnn_prob, fft_prob, cnn_confidence): {fusion.coef_[0]}")
    print(f"Delta accuracy: {(fused_acc - cnn_acc) * 100:+.2f} pts")
    print(f"Delta ROC-AUC:  {fused_auc - cnn_auc:+.4f}")


if __name__ == "__main__":
    main()
