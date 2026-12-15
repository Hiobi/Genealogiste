import pytest
from cryptography.fernet import Fernet
from PIL import Image

from genealogiste_mcp.models import Event, Media, Person, Tree
from genealogiste_mcp.visages import Espace, Vecteur, charger_photo
from genealogiste_mcp.visages_registre import Decision, Registre
from genealogiste_mcp.visages_revue import (
    Portrait,
    comparer_zone,
    contexte_personne,
    enregistrer_decision,
    verifier_selection,
)


def test_reference_validee_et_refus_exclus(tmp_path):
    tmp_path.chmod(0o700)
    registre = Registre(tmp_path, "a" * 64, Fernet.generate_key())
    espace = Espace("test", "1", "sha", "p", 2)
    vecteur = Vecteur(espace, (1, 0))
    p1 = Portrait("p1", "b" * 64, "I1", vecteur)
    p2 = Portrait("p2", "c" * 64, "I2", vecteur)
    def ajouter(zone, photo, personne, choix):
        registre.ajouter(Decision.creer(zone, photo, personne, choix, "auteur", "motif"))

    ajouter("p1", "b" * 64, "I1", "accepte")
    ajouter("requete", "d" * 64, "I1", "rejete")
    resultat = comparer_zone(registre, "requete", "d" * 64, vecteur, [p1, p2], seuil=0.5, marge=0.1)
    assert resultat.candidats == () and resultat.suggestion is None
    ajouter("p2", "c" * 64, "I2", "accepte")
    resultat = comparer_zone(registre, "requete", "d" * 64, vecteur, [p1, p2, p2], seuil=0.5, marge=0.1)
    assert [c.personne for c in resultat.candidats] == ["I2"]
    assert resultat.suggestion.personne == "I2"
    ajouter("p2", "c" * 64, "I2", "rejete")
    assert comparer_zone(registre, "requete", "d" * 64, vecteur, [p1, p2], seuil=0.5, marge=0.1).candidats == ()


def test_decision_zone_et_provenance(tmp_path):
    tmp_path.chmod(0o700)
    registre = Registre(tmp_path, "a" * 64, Fernet.generate_key())
    Image.new("RGB", (40, 50)).save(tmp_path / "photo.png")
    photo = charger_photo([tmp_path], "photo.png")
    zone = enregistrer_decision(registre, photo, (1, 2, 20, 30), "I1", "accepte", "auteur", "légende",
                                references=("piece-1",), moteur="test", score=0.8, media="O12")
    decision = registre.choix_actuel(zone, photo.empreinte, "I1")
    assert decision.cadre == (1, 2, 20, 30)
    assert decision.references == ("piece-1",)
    assert decision.media == "O12"
    with pytest.raises(ValueError, match="hors"):
        enregistrer_decision(registre, photo, (35, 40, 10, 20), "I2", "accepte", "auteur", "source")


def test_selection_rejette_vivants_prives_et_droits_non_etablis():
    arbre = Tree(personnes={"I1": Person(id="I1", vivant="N"), "I2": Person(id="I2", vivant="Y")},
                 medias={"O1": Media(id="O1")})
    verifier_selection(arbre, "O1", ["I1"], droits_confirmes=True, justification_inconnus="albums familiaux")
    with pytest.raises(ValueError, match="Droits"):
        verifier_selection(arbre, "O1", ["I1"], droits_confirmes=False, justification_inconnus="albums")
    with pytest.raises(ValueError, match="vivante"):
        verifier_selection(arbre, "O1", ["I2"], droits_confirmes=True, justification_inconnus="albums")
    arbre.personnes["I2"].medias.append("O1")
    with pytest.raises(ValueError, match="vivante"):
        verifier_selection(arbre, "O1", ["I1"], droits_confirmes=True, justification_inconnus="albums")
    arbre.medias["O1"].prive = True
    with pytest.raises(ValueError, match="privé"):
        verifier_selection(arbre, "O1", [], droits_confirmes=True, justification_inconnus="albums")


def test_contexte_arbre_separe_du_score():
    arbre = Tree(personnes={"I1": Person(id="I1", evenements=[Event(type="BIRT", date="1900"),
                                                                 Event(type="DEAT", date="1980")])})
    assert contexte_personne(arbre, "I1", None) == []
    assert contexte_personne(arbre, "I1", (1880, 1890)) == ["prise de vue antérieure à la naissance"]
    assert "post mortem" in contexte_personne(arbre, "I1", (1990, 2000))[0]
