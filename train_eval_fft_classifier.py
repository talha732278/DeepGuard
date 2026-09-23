"""
Train a small classifier on the cached FFT radial-power-spectrum features
and evaluate against the same held-out val split used by the production
ResNet18 image model, for direct comparison.

Input: checkpoints/image_fft_features.npz (from extract_fft_features.py)
"""
import json

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score, classification_report
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler

FEATURES_PATH = "checkpoints/image_fft_features.npz"
SPLIT_PATH = "checkpoints/image_model_split.json"


def evaluate(name, model, X_val, y_val, positive_class):
    probs_positive = model.predict_proba(X_val)[:, positive_class]
    is_positive = (y_val == positive_class).astype(int)
    preds = model.predict(X_val)
    acc = accuracy_score(y_val, preds)
    auc = roc_auc_score(is_positive, probs_positive)
    print(f"\n=== {name} ===")
    print(f"Accuracy: {acc * 100:.2f}%")
    print(f"ROC-AUC:  {auc:.4f}")
    print(classification_report(y_val, preds, digits=4))
    return acc, auc


def main():
    data = np.load(FEATURES_PATH)
    train_X, train_y = data["train_X"], data["train_y"]
    val_X, val_y = data["val_X"], data["val_y"]

    split = json.load(open(SPLIT_PATH))
    classes = split["classes"]
    print(f"classes={classes} (label 0 = {classes[0]}, label 1 = {classes[1]})")
    # "real" is the positive class of interest, matching how the production
    # ResNet18's accuracy/ROC-AUC figures are reported (real-vs-fake).
    positive_class = classes.index("real") if "real" in classes else 1

    print(f"train: {train_X.shape}, val: {val_X.shape}")
    print(f"train label balance: {np.bincount(train_y)}")
    print(f"val label balance:   {np.bincount(val_y)}")

    scaler = StandardScaler()
    train_Xs = scaler.fit_transform(train_X)
    val_Xs = scaler.transform(val_X)

    logreg = LogisticRegression(max_iter=2000)
    logreg.fit(train_Xs, train_y)
    evaluate("Logistic Regression (FFT features)", logreg, val_Xs, val_y, positive_class)

    mlp = MLPClassifier(
        hidden_layer_sizes=(64, 32),
        max_iter=500,
        early_stopping=True,
        random_state=42,
    )
    mlp.fit(train_Xs, train_y)
    evaluate("MLP (FFT features)", mlp, val_Xs, val_y, positive_class)

    print("\nFor reference — production ResNet18 (spatial CNN, full images): "
          "91.68% accuracy, ROC-AUC 0.9744 (see deepguard_image_dataset_expansion_2026_09_14 memory)")


if __name__ == "__main__":
    main()
