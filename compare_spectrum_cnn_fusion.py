"""
Same error-overlap/fusion analysis as compare_fft_cnn_fusion.py and
learned_fusion.py, but using the 2D spectrum CNN instead of the radial-bin
MLP classifier.
"""
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score
from sklearn.model_selection import train_test_split

SPEC_CNN_PATH = "checkpoints/image_spectrum_cnn_val_predictions.npz"
CNN_PATH = "checkpoints/image_cnn_val_predictions.npz"
SEED = 42


def main():
    spec = np.load(SPEC_CNN_PATH)
    cnn = np.load(CNN_PATH)

    val_y = spec["y"]
    real_idx = int(spec["real_idx"])
    assert np.array_equal(val_y, cnn["y"]), "val label order mismatch!"

    spec_probs_real = spec["probs_real"]
    spec_preds = spec["preds"]
    cnn_probs_real = cnn["probs_real"]
    cnn_preds = cnn["preds"]

    is_real = (val_y == real_idx).astype(int)
    cnn_correct = cnn_preds == val_y
    spec_correct = spec_preds == val_y

    print(f"CNN accuracy:      {cnn_correct.mean() * 100:.2f}%  (ROC-AUC {roc_auc_score(is_real, cnn_probs_real):.4f})")
    print(f"Spectrum-CNN acc:  {spec_correct.mean() * 100:.2f}%  (ROC-AUC {roc_auc_score(is_real, spec_probs_real):.4f})")

    n = len(val_y)
    both_correct = (cnn_correct & spec_correct).sum()
    only_cnn = (cnn_correct & ~spec_correct).sum()
    only_spec = (~cnn_correct & spec_correct).sum()
    both_wrong = (~cnn_correct & ~spec_correct).sum()

    print(f"\nAgreement breakdown (n={n}):")
    print(f"  both correct:          {both_correct} ({both_correct / n * 100:.1f}%)")
    print(f"  only CNN correct:      {only_cnn} ({only_cnn / n * 100:.1f}%)")
    print(f"  only spectrum correct: {only_spec} ({only_spec / n * 100:.1f}%)  <- what fusion could recover")
    print(f"  both wrong:            {both_wrong} ({both_wrong / n * 100:.1f}%)")

    cnn_wrong_mask = ~cnn_correct
    recoverable_frac = spec_correct[cnn_wrong_mask].mean() if cnn_wrong_mask.sum() else 0.0
    print(f"\nOf the {cnn_wrong_mask.sum()} images the CNN gets WRONG, "
          f"spectrum-CNN gets {recoverable_frac * 100:.1f}% of them right.")

    # Learned fusion, same protocol as before: split val into fusion-train/test.
    idx = np.arange(n)
    fus_train_idx, fus_test_idx = train_test_split(idx, test_size=0.4, stratify=is_real, random_state=SEED)

    def make_features(i):
        c = cnn_probs_real[i]
        s = spec_probs_real[i]
        return np.column_stack([c, s, np.abs(c - 0.5)])

    fusion = LogisticRegression(max_iter=2000)
    fusion.fit(make_features(fus_train_idx), is_real[fus_train_idx])
    fused_probs = fusion.predict_proba(make_features(fus_test_idx))[:, 1]
    fused_preds = (fused_probs >= 0.5).astype(int)

    cnn_only_preds = (cnn_probs_real[fus_test_idx] >= 0.5).astype(int)
    yf_test = is_real[fus_test_idx]

    fused_acc = accuracy_score(yf_test, fused_preds)
    fused_auc = roc_auc_score(yf_test, fused_probs)
    cnn_acc = accuracy_score(yf_test, cnn_only_preds)
    cnn_auc = roc_auc_score(yf_test, cnn_probs_real[fus_test_idx])

    print(f"\nHeld-out fusion-test set: n={len(fus_test_idx)}")
    print(f"CNN alone:        accuracy={cnn_acc * 100:.2f}%  ROC-AUC={cnn_auc:.4f}")
    print(f"Learned fusion:   accuracy={fused_acc * 100:.2f}%  ROC-AUC={fused_auc:.4f}")
    print(f"Delta accuracy: {(fused_acc - cnn_acc) * 100:+.2f} pts")
    print(f"Delta ROC-AUC:  {fused_auc - cnn_auc:+.4f}")
    print(f"Fusion coefficients (cnn_prob, spec_prob, cnn_confidence): {fusion.coef_[0]}")


if __name__ == "__main__":
    main()
