"""#447 : lecture incrémentale des journaux JSONL (gramps-transactions.jsonl) — résultat identique à lire_jsonl,
lignes corrompues et numéros compris, sans relire ce qui l'a déjà été. Données fictives."""

from __future__ import annotations

import json
import os
import random

from genealogiste_mcp.fichiers import LecteurJsonl, ajouter_jsonl, lire_jsonl

# Fragments ajoutés tels quels (octets) : lignes valides, corrompues, vides, non-objets, séparateurs que
# str.splitlines découpe aussi (\r, \x85,  ), UTF-8 invalide, ligne coupée en plusieurs écritures.
FRAGMENTS = [
    b'{"id": "a", "etat": "intention"}\n',
    b'{"id": "a", "etat": "envoyee", "items": [1, 2]}\n',
    b"\n",
    b"   \n",
    b"pas du json\n",
    b"[1, 2, 3]\n",
    b'{"id": "b", "texte": "s\xc3\xa9parateur \xe2\x80\xa8 au milieu"}\n',
    b'{"id": "c", "texte": "retour\rchariot"}\n',
    b'{"id": "d", "texte": "\xc2\x85 NEL"}\n',
    b'{"id": "e", "texte": "\xff\xfe invalide"}\n',
    b'{"id": "f", "etat": "term',  # ligne coupée : complétée par le fragment suivant ou laissée tronquée
    b'inee"}\n',
    b'{"id": "g"}\r\n',
    b'{"id": "h", "texte": "\xe2\x82',  # UTF-8 tronqué en fin de fichier
    b'\xac euro"}\n',
    b'{"id": "i"}',  # sans saut de ligne final
]


def _identiques(lecteur: LecteurJsonl, path) -> None:
    assert lecteur.lire() == lire_jsonl(path)


def test_equivalence_ajouts_aleatoires(tmp_path):
    path = tmp_path / "journal.jsonl"
    rnd = random.Random(447)
    incrementales = 0
    for essai in range(30):
        if path.exists():
            path.unlink()
        lecteur = LecteurJsonl(path)
        _identiques(lecteur, path)  # absent
        for _ in range(rnd.randint(1, 25)):
            with path.open("ab") as fh:
                fh.write(rnd.choice(FRAGMENTS))
            _identiques(lecteur, path)
            if rnd.random() < 0.3:
                _identiques(lecteur, path)  # relu sans changement
            if rnd.random() < 0.2:
                ajouter_jsonl(path, {"id": f"x{essai}", "etat": "terminee"})  # isole une ligne tronquée
                _identiques(lecteur, path)
        incrementales += lecteur.lectures_incrementales
    assert incrementales > 100  # les ajouts sont bien lus de façon incrémentale


def test_aucune_relecture_sans_changement(tmp_path):
    path = tmp_path / "journal.jsonl"
    for i in range(50):
        ajouter_jsonl(path, {"id": str(i), "items": ["x" * 100]})
    lecteur = LecteurJsonl(path)
    premier = lecteur.lire()
    complet, incr = lecteur.relectures_completes, lecteur.lectures_incrementales
    assert lecteur.lire() == premier
    assert (lecteur.relectures_completes, lecteur.lectures_incrementales) == (complet, incr)
    ajouter_jsonl(path, {"id": "nouveau"})
    ok, bad = lecteur.lire()
    assert ok[-1] == {"id": "nouveau"} and bad == []
    assert lecteur.relectures_completes == complet and lecteur.lectures_incrementales == incr + 1


def test_listes_renvoyees_neuves(tmp_path):
    path = tmp_path / "journal.jsonl"
    ajouter_jsonl(path, {"id": "a"})
    lecteur = LecteurJsonl(path)
    ok, bad = lecteur.lire()
    ok.append({"id": "intrus"})
    bad.append(99)
    assert lecteur.lire() == ([{"id": "a"}], [])


def test_fichier_remplace_tronque_ou_reecrit(tmp_path):
    path = tmp_path / "journal.jsonl"
    for i in range(20):
        ajouter_jsonl(path, {"id": str(i)})
    lecteur = LecteurJsonl(path)
    _identiques(lecteur, path)
    # tronqué
    data = path.read_bytes()
    with path.open("r+b") as fh:
        fh.truncate(len(data) // 2)
    _identiques(lecteur, path)
    # réécrit sur place, même taille, contenu différent (date de modification changée)
    data = path.read_bytes()
    with path.open("r+b") as fh:
        fh.write(data.replace(b'"1"', b'"Z"'))
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    _identiques(lecteur, path)
    # début modifié puis agrandi : contrôle des derniers octets lus
    with path.open("r+b") as fh:
        fh.seek(-5, os.SEEK_END)
        fh.write(b"XXXX\n")
        fh.seek(0, os.SEEK_END)
        fh.write(b'{"id": "fin"}\n')
    _identiques(lecteur, path)
    # remplacé (autre inode)
    tmp = tmp_path / "autre.jsonl"
    tmp.write_text(json.dumps({"id": "remplace"}) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    _identiques(lecteur, path)
    path.unlink()
    assert lecteur.lire() == ([], [])
