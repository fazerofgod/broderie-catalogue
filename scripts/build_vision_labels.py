#!/usr/bin/env python3
"""Outil HORS EXÉCUTION : calcule les vecteurs texte du vocabulaire visuel (SigLIP base patch16-224).

Le modèle texte et son tokenizer ne sont PAS embarqués dans l'application : seuls les vecteurs
résultants (`assets/models/siglip/labels.npz`) et leur description (`labels.json`) le sont.

Usage :
    python scripts/build_vision_labels.py [--model DOSSIER_MODELE] [--out assets/models/siglip]

`DOSSIER_MODELE` contient `onnx/text_model_quantized.onnx` et `tokenizer.json`
(défaut : /tmp/bc_vis/m/siglip-base-patch16-224). Dépendances : onnxruntime, tokenizers, numpy.
Les trois gabarits d'invite sont ceux du banc d'essai (moyenne des vecteurs normalisés).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABELS_VERSION = 2
TEMPLATES = ["an embroidery design of a {}.", "a simple cartoon drawing of a {}.", "a clipart of a {}."]
MAX_LEN, PAD_ID = 64, 1

ANI, PLA, PER, BAT, VET, LET = "Animaux", "Plantes et fleurs", "Personnages", "Bâtiments", \
    "Vêtements et accessoires", "Lettres et monogrammes"
FET, NOU, VEH, NAT, GEO, MAI = "Fêtes", "Nourriture", "Véhicules", "Nature", "Géométrie et quilt", "Maison"

# (libellé anglais d'invite, étiquette française, famille)
VOCAB: list[tuple[str, str, str]] = [
    # Animaux
    ("rabbit", "Lapin", ANI), ("duck", "Canard", ANI), ("bird", "Oiseau", ANI),
    ("elephant", "Éléphant", ANI), ("lion", "Lion", ANI), ("tiger", "Tigre", ANI), ("cat", "Chat", ANI),
    ("dog", "Chien", ANI), ("bear", "Ours", ANI), ("fox", "Renard", ANI), ("owl", "Hibou", ANI),
    ("butterfly", "Papillon", ANI), ("dinosaur", "Dinosaure", ANI), ("deer", "Cerf", ANI),
    ("horse", "Cheval", ANI), ("octopus", "Pieuvre", ANI), ("fish", "Poisson", ANI), ("cow", "Vache", ANI),
    ("pig", "Cochon", ANI), ("chicken", "Poule", ANI), ("frog", "Grenouille", ANI),
    ("turtle", "Tortue", ANI), ("bee", "Abeille", ANI), ("ladybug", "Coccinelle", ANI),
    ("snail", "Escargot", ANI), ("giraffe", "Girafe", ANI), ("monkey", "Singe", ANI),
    ("penguin", "Pingouin", ANI), ("sheep", "Mouton", ANI), ("mouse", "Souris", ANI),
    ("squirrel", "Écureuil", ANI), ("hedgehog", "Hérisson", ANI), ("dolphin", "Dauphin", ANI),
    ("whale", "Baleine", ANI), ("crab", "Crabe", ANI), ("swan", "Cygne", ANI), ("peacock", "Paon", ANI),
    ("parrot", "Perroquet", ANI), ("dragonfly", "Libellule", ANI), ("spider", "Araignée", ANI),
    ("rooster", "Coq", ANI), ("teddy bear", "Nounours", ANI), ("panda", "Panda", ANI),
    ("zebra", "Zèbre", ANI), ("donkey", "Âne", ANI), ("lamb", "Agneau", ANI),
    ("wolf", "Loup", ANI), ("flamingo", "Flamant rose", ANI), ("llama", "Lama", ANI),
    ("seahorse", "Hippocampe", ANI), ("koala", "Koala", ANI), ("goat", "Chèvre", ANI),
    ("raccoon", "Raton laveur", ANI), ("starfish", "Étoile de mer", ANI), ("chick", "Poussin", ANI),
    # Plantes et fleurs
    ("flower", "Fleur", PLA), ("rose", "Rose", PLA), ("tulip", "Tulipe", PLA), ("sunflower", "Tournesol", PLA),
    ("daisy", "Marguerite", PLA), ("leaf", "Feuille", PLA), ("tree", "Arbre", PLA), ("cactus", "Cactus", PLA),
    ("bouquet of flowers", "Bouquet", PLA), ("lavender", "Lavande", PLA), ("poppy", "Coquelicot", PLA),
    ("lily", "Lys", PLA), ("palm tree", "Palmier", PLA), ("clover", "Trèfle", PLA),
    ("mushroom", "Champignon", PLA), ("flower pot", "Pot de fleurs", PLA),
    ("holly", "Houx", PLA), ("acorn", "Gland", PLA), ("pine cone", "Pomme de pin", PLA),
    # Personnages
    ("angel", "Ange", PER), ("clown", "Clown", PER), ("elf", "Elfe", PER), ("fairy", "Fée", PER),
    ("mermaid", "Sirène", PER), ("baby", "Bébé", PER), ("girl", "Fillette", PER), ("boy", "Garçon", PER),
    ("princess", "Princesse", PER), ("pirate", "Pirate", PER), ("ballerina", "Ballerine", PER),
    ("robot", "Robot", PER), ("gnome", "Gnome", PER), ("doll", "Poupée", PER), ("unicorn", "Licorne", PER),
    ("dragon", "Dragon", PER), ("woman", "Femme", PER),
    # Bâtiments
    ("house", "Maison", BAT), ("church", "Église", BAT), ("castle", "Château", BAT), ("barn", "Grange", BAT),
    ("lighthouse", "Phare", BAT), ("windmill", "Moulin", BAT), ("tower", "Tour", BAT),
    ("bridge", "Pont", BAT), ("cottage", "Chaumière", BAT),
    # Vêtements et accessoires
    ("sock", "Chaussette", VET), ("dress", "Robe", VET), ("hat", "Chapeau", VET), ("shoe", "Chaussure", VET),
    ("bag", "Sac", VET), ("glove", "Gant", VET), ("scarf", "Écharpe", VET), ("shirt", "Chemise", VET),
    ("bow", "Nœud", VET), ("umbrella", "Parapluie", VET), ("bib", "Bavoir", VET), ("boot", "Botte", VET),
    ("mitten", "Moufle", VET), ("beanie hat", "Bonnet", VET), ("sweater", "Pull", VET),
    ("crown", "Couronne royale", VET), ("ribbon", "Ruban", VET),
    # Lettres et monogrammes
    ("letter", "Lettre", LET), ("monogram", "Monogramme", LET), ("number", "Chiffre", LET),
    ("alphabet", "Alphabet", LET), ("lettering", "Texte", LET),
    # Fêtes
    ("christmas stocking", "Chaussette de Noël", FET), ("wreath", "Couronne", FET),
    ("santa claus", "Père Noël", FET), ("snowman", "Bonhomme de neige", FET),
    ("christmas tree", "Sapin de Noël", FET), ("snowflake", "Flocon", FET), ("egg", "Œuf", FET),
    ("easter egg", "Œuf de Pâques", FET), ("pumpkin", "Citrouille", FET), ("witch", "Sorcière", FET),
    ("ghost", "Fantôme", FET), ("candy cane", "Sucre d'orge", FET), ("gift box", "Cadeau", FET),
    ("bell", "Cloche", FET), ("reindeer", "Renne", FET), ("gingerbread man", "Bonhomme pain d'épices", FET),
    ("balloon", "Ballon", FET), ("bat", "Chauve-souris", FET),
    ("christmas ornament", "Boule de Noël", FET), ("mistletoe", "Gui", FET), ("cupid", "Cupidon", FET),
    ("birthday cake", "Gâteau d'anniversaire", FET),
    # Nourriture
    ("fruit", "Fruit", NOU), ("cake", "Gâteau", NOU), ("apple", "Pomme", NOU), ("cherry", "Cerise", NOU),
    ("strawberry", "Fraise", NOU), ("pear", "Poire", NOU), ("lemon", "Citron", NOU),
    ("pineapple", "Ananas", NOU), ("grapes", "Raisin", NOU), ("carrot", "Carotte", NOU),
    ("cupcake", "Cupcake", NOU), ("ice cream", "Glace", NOU), ("cookie", "Biscuit", NOU),
    ("bread", "Pain", NOU), ("watermelon", "Pastèque", NOU),
    # Véhicules
    ("car", "Voiture", VEH), ("boat", "Bateau", VEH), ("tractor", "Tracteur", VEH), ("train", "Train", VEH),
    ("airplane", "Avion", VEH), ("bicycle", "Vélo", VEH), ("truck", "Camion", VEH),
    ("helicopter", "Hélicoptère", VEH), ("sailboat", "Voilier", VEH), ("rocket", "Fusée", VEH),
    # Nature
    ("moon", "Lune", NAT), ("sun", "Soleil", NAT), ("cloud", "Nuage", NAT), ("rainbow", "Arc-en-ciel", NAT),
    ("mountain", "Montagne", NAT), ("wave", "Vague", NAT), ("seashell", "Coquillage", NAT),
    ("anchor", "Ancre", NAT), ("raindrop", "Goutte", NAT),
    # Géométrie et quilt
    ("heart", "Cœur", GEO), ("star", "Étoile", GEO), ("quilt block", "Bloc de patchwork", GEO),
    ("decorative border", "Bordure", GEO), ("frame", "Cadre", GEO), ("circle", "Cercle", GEO),
    ("cross", "Croix", GEO), ("mandala", "Mandala", GEO), ("lace doily", "Dentelle", GEO),
    ("geometric pattern", "Motif géométrique", GEO), ("coat of arms", "Écusson", GEO),
    ("musical note", "Note de musique", GEO),
    # Maison
    ("cup", "Tasse", MAI), ("teapot", "Théière", MAI), ("chair", "Chaise", MAI), ("key", "Clé", MAI),
    ("scissors", "Ciseaux", MAI), ("sewing machine", "Machine à coudre", MAI),
    ("spool of thread", "Bobine de fil", MAI), ("clock", "Horloge", MAI), ("basket", "Panier", MAI),
    ("book", "Livre", MAI), ("watering can", "Arrosoir", MAI), ("candle", "Bougie", MAI),
    ("toy", "Jouet", MAI), ("tool", "Outil", MAI),
]

#: Thème (étiquette « Fêtes ») ajouté automatiquement avec le libellé : Renne -> + « Noël ».
_NOEL, _PAQUES, _HALLO = "Noël", "Pâques", "Halloween"
THEMES: dict[str, str] = {
    **dict.fromkeys(("santa claus", "reindeer", "candy cane", "christmas tree", "christmas stocking", "snowman",
                     "gingerbread man", "christmas ornament", "mistletoe", "holly", "wreath"), _NOEL),
    **dict.fromkeys(("easter egg", "chick"), _PAQUES),
    **dict.fromkeys(("pumpkin", "witch", "ghost", "bat"), _HALLO),
    "cupid": "Saint-Valentin", "birthday cake": "Anniversaire",
}


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="/tmp/bc_vis/m/siglip-base-patch16-224")
    ap.add_argument("--out", default=str(ROOT / "assets" / "models" / "siglip"))
    a = ap.parse_args(argv)
    try:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
    except ImportError as exc:
        print(f"Dépendance manquante : {exc} (onnxruntime, tokenizers, numpy).", file=sys.stderr)
        return 2
    model = Path(a.model)
    onnx_path, tok_path = model / "onnx" / "text_model_quantized.onnx", model / "tokenizer.json"
    if not onnx_path.is_file() or not tok_path.is_file():
        print(f"Modèle texte introuvable dans {model}.", file=sys.stderr)
        return 2
    keys = [e for e, _, _ in VOCAB]
    if len(set(keys)) != len(keys) or len({f for _, f, _ in VOCAB}) != len(VOCAB):
        print("Vocabulaire : doublon de libellé.", file=sys.stderr)
        return 2
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    tok = Tokenizer.from_file(str(tok_path))
    names = [o.name for o in sess.get_outputs()]
    out_i = next((names.index(k) for k in ("text_embeds", "pooler_output") if k in names), 0)
    use_mask = any(i.name == "attention_mask" for i in sess.get_inputs())

    def embed(prompt: str):
        ids = tok.encode(prompt).ids[:MAX_LEN]
        ids = ids + [PAD_ID] * (MAX_LEN - len(ids))
        feed = {"input_ids": np.array([ids], dtype=np.int64)}
        if use_mask:
            feed["attention_mask"] = np.ones_like(feed["input_ids"])
        v = sess.run(None, feed)[out_i][0].astype(np.float64)
        return v / np.linalg.norm(v)

    rows = []
    for en in keys:
        v = np.mean([embed(t.format(en)) for t in TEMPLATES], axis=0)
        rows.append(v / np.linalg.norm(v))
    vectors = np.asarray(rows, dtype=np.float32)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / "labels.npz", vectors=vectors)
    vision = out / "vision_model_quantized.onnx"
    meta = {
        "version": LABELS_VERSION,
        "model": "google/siglip-base-patch16-224 (vision quantifiée)",
        "vision_sha256": sha256_of(vision) if vision.is_file() else None,
        "templates": TEMPLATES,
        "labels": [{"key": en, "fr": fr, "family": fam, **({"theme": THEMES[en]} if en in THEMES else {})}
                   for en, fr, fam in VOCAB],
    }
    (out / "labels.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(VOCAB)} entrées, vecteurs {vectors.shape} -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
