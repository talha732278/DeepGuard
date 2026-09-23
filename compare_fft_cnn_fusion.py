"""
Compare the FFT-feature classifier against the production CNN on the exact
same val split: error overlap (does FFT get anything right that the CNN
gets wrong?) and a simple probability-average fusion, to decide whether
building a real fusion layer is worth it.
"""
import json

import numpy as np
from sklearn.metrics import accuracy_score, roc_auc_score
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler

FFT_PATH = "checkpoints/image_fft_features.npz"
CNN_PATH = "checkpoints/image_cnn_val_predictions.npz"
SPLIT_PATH = "checkpoints/image_model_split.json"


def main():
    fft = np.load(FFT_PATH)
    cnn = np.load(CNN_PATH)
    split = json.load(open(SPLIT_PATH))
    classes = split["classes"]
    real_idx = classes.index("real")

    train_X, train_y = fft["train_X"], fft["train_y"]
    val_X, val_y = fft["val_X"], fft["val_y"]

    assert np.array_equal(val_y, cnn["y"]), "val label order mismatch between FFT and CNN caches!"

    scaler = StandardScaler()
    train_Xs = scaler.fit_transform(train_X)
    val_Xs = scaler.transform(val_X)

    mlp = MLPClassifier(hidden_layer_sizes=(64, 32), max_iter=500, early_stopping=True, random_state=42)
    mlp.fit(train_Xs, train_y)
    fft_probs_real = mlp.predict_proba(val_Xs)[:, real_idx]
    fft_preds = (fft_probs_real >= 0.5).astype(int)
    fft_preds = np.where(fft_preds == 1, real_idx, 1 - real_idx)

    cnn_probs_real = cnn["probs_real"]
    cnn_preds = cnn["preds"]

    is_real = (val_y == real_idx).astype(int)

    cnn_correct = cnn_preds == val_y
    fft_correct = fft_preds == val_y

    print(f"CNN accuracy:  {cnn_correct.mean() * 100:.2f}%  (ROC-AUC {roc_auc_score(is_real, cnn_probs_real):.4f})")
    print(f"FFT accuracy:  {fft_correct.mean() * 100:.2f}%  (ROC-AUC {roc_auc_score(is_real, fft_probs_real):.4f})")

    n = len(val_y)
    both_correct = (cnn_correct & fft_correct).sum()
    only_cnn = (cnn_correct & ~fft_correct).sum()
    only_fft = (~cnn_correct & fft_correct).sum()
    both_wrong = (~cnn_correct & ~fft_correct).sum()

    print(f"\nAgreement breakdown (n={n}):")
    print(f"  both correct:        {both_correct} ({both_correct / n * 100:.1f}%)")
    print(f"  only CNN correct:    {only_cnn} ({only_cnn / n * 100:.1f}%)")
    print(f"  only FFT correct:    {only_fft} ({only_fft / n * 100:.1f}%)  <- what fusion could recover")
    print(f"  both wrong:          {both_wrong} ({both_wrong / n * 100:.1f}%)")

    cnn_wrong_mask = ~cnn_correct
    recoverable_frac = fft_correct[cnn_wrong_mask].mean() if cnn_wrong_mask.sum() else 0.0
    print(f"\nOf the {cnn_wrong_mask.sum()} images the CNN gets WRONG, "
          f"FFT gets {recoverable_frac * 100:.1f}% of them right.")
    print("(if this is near 0%, FFT errors are a subset of CNN errors -> redundant, fusion won't help)")
    print("(if this is well above 0%, FFT is catching different mistakes -> fusion has real headroom)")

    # Simple fusion: average of the two probabilities.
    for w in [0.9, 0.8, 0.7, 0.5]:
        fused_probs = w * cnn_probs_real + (1 - w) * fft_probs_real
        fused_preds = (fused_probs >= 0.5).astype(int)
        fused_preds = np.where(fused_preds == 1, real_idx, 1 - real_idx)
        fused_acc = accuracy_score(val_y, fused_preds)
        fused_auc = roc_auc_score(is_real, fused_probs)
        print(f"\nFusion (weight CNN={w}, FFT={1 - w}): "
              f"accuracy={fused_acc * 100:.2f}%  ROC-AUC={fused_auc:.4f}")


if __name__ == "__main__":
    main()
