# License of the model weights

The MIT license of this repository does **not** cover the trained model weights.

**What this covers:** the weights of `lite_mobile_unet_5ch` and
`mobilenetv3_unet_3ch`, in every format they are distributed in: the `*.pth`
checkpoints, the `*.onnx` and `*.onnx.data` exports in this folder, and the
copies bundled with the ToothViz application. The Python and JSON files in this
folder are MIT-licensed like the rest of the repository.

**License:** Creative Commons Attribution-NonCommercial-ShareAlike 4.0
International (CC BY-NC-SA 4.0), <https://creativecommons.org/licenses/by-nc-sa/4.0/>.
Full text: <https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode>.

In short, you may use, share and adapt the weights for non-commercial purposes
such as research and education, as long as you credit the authors and share
adapted weights under the same license. Commercial use is not permitted.

**Why:** the weights were trained on the ToothFairy3 dataset, which is
distributed under CC BY-NC-SA 4.0.

**Attribution:**

- Weights: Copyright (c) 2026 Katarzyna Bęben, Łukasz Dragon, Paweł Fornagiel,
  Emil Żychowicz (ToothViz, <https://github.com/pFornagiel/toothviz>).
- Training data: ToothFairy3 by Federico Bolelli, Luca Lumetti, Costantino Grana
  and others, AImageLab, University of Modena and Reggio Emilia,
  <https://ditto.ing.unimore.it/toothfairy3/>. Its authors ask that work using
  the dataset cites the papers listed on that page.

The weights come without any warranty. They are not a medical device and must
not be relied upon for clinical decisions.

The application works without these weights, and `TOOTH_MODEL_PATH` lets you run
it with a model of your own.
