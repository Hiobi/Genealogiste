"""Fenêtre de revue locale pour un visage, sans communication avec le serveur MCP."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from .visages import Photo


@dataclass(frozen=True)
class PortraitAComparer:
    personne: str
    score: float
    photo: Photo
    cadre: tuple[int, int, int, int]
    contexte: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChoixRevue:
    personne: str
    decision: str
    justification: str
    manuelle: bool = False
    cadre: tuple[int, int, int, int] | None = None


def _exiger_affichage_local() -> None:
    """Refuse explicitement les affichages X11 TCP et les transferts SSH usuels."""
    if not re.fullmatch(r"(?:unix)?:[0-9]+(?:\.[0-9]+)?", os.environ.get("DISPLAY", "")):
        raise RuntimeError("Un affichage X11 local est requis pour la revue des photographies")


def verifier_environnement_graphique() -> None:
    """Vérifie Tk et la connexion locale avant tout calcul biométrique."""
    _exiger_affichage_local()
    try:
        import tkinter as tk
    except ImportError as exc:
        raise RuntimeError("Tkinter est nécessaire à la revue locale") from exc
    try:
        fenetre = tk.Tk()
        fenetre.withdraw()
        fenetre.destroy()
    except tk.TclError as exc:
        raise RuntimeError("L'affichage local est inaccessible") from exc


def _decoupe(photo: Photo, cadre: tuple[int, int, int, int]):
    x, y, largeur, hauteur = cadre
    if (x < 0 or y < 0 or largeur <= 0 or hauteur <= 0 or
            x + largeur > photo.image.width or y + hauteur > photo.image.height):
        raise ValueError("Cadre hors de l'image")
    return photo.image.crop((x, y, x + largeur, y + hauteur))


def motif_abstention(scores: list[float], seuil: float, marge: float) -> str:
    """Motif affiché à part des scores quand aucun candidat ne peut être proposé, vide sinon."""
    if not scores or scores[0] < seuil:
        return "Aucun candidat au-dessus du seuil. "
    if len(scores) > 1 and scores[0] - scores[1] < marge:
        return "Marge insuffisante entre les deux premiers candidats. "
    return ""


def texte_candidat(candidat: PortraitAComparer, seuil: float, marge: float) -> str:
    """Score brut puis, dans une phrase distincte, les contradictions chronologiques de l'arbre."""
    texte = f"Moyenne des similarités cosinus {candidat.score:.4f}. Seuil {seuil:g}, marge {marge:g}."
    if candidat.contexte:
        texte += " Contexte chronologique, sans effet sur le score : " + " | ".join(candidat.contexte) + "."
    return texte


def texte_cadre_corrige(recalcul: bool) -> str:
    """Ce que le relecteur peut faire d'un cadre qu'il vient de modifier."""
    if recalcul:
        return ("Cadre corrigé. Les scores affichés ne valent plus : recalculer pour comparer ce cadre, "
                "ou identifier manuellement.")
    return "Cadre corrigé. Identification manuelle uniquement, recalcul nécessaire pour comparer."


def revoir(photo: Photo, cadre: tuple[int, int, int, int], candidats: list[PortraitAComparer],
           *, seuil: float, marge: float, recalcul: bool = False, information: str = "") -> ChoixRevue | None:
    """Affiche localement les portraits et recueille un choix, sans le persister.

    Avec ``recalcul``, un cadre corrigé peut être renvoyé à l'appelant (décision « recalculer ») pour que le
    calcul local isolé en tire un vecteur ; la zone obtenue est alors présentée à nouveau. ``information``
    précède le texte des scores (cadre tracé à la main, vecteur impossible à calculer).

    L'appelant doit contrôler l'accès aux images avant l'ouverture de la fenêtre.
    La fermeture sans décision renvoie None. La validation concerne uniquement
    le visage affiché et ne modifie aucun groupe ni aucun arbre.
    """
    _exiger_affichage_local()
    import tkinter as tk
    from tkinter import messagebox, ttk

    from PIL import ImageTk

    source = _decoupe(photo, cadre)
    vues = [(candidat, _decoupe(candidat.photo, candidat.cadre)) for candidat in candidats]
    avertissement = information + motif_abstention([candidat.score for candidat in candidats], seuil, marge)
    racine = tk.Tk()
    racine.title("Revue locale d'un visage")
    racine.geometry("900x600")
    choix: list[ChoixRevue] = []
    images = []
    cadre_actuel = [cadre]

    def vignette(image):
        copie = image.copy()
        copie.thumbnail((200, 300))
        objet = ImageTk.PhotoImage(copie, master=racine)
        images.append(objet)
        return objet

    panneau = ttk.Frame(racine, padding=10)
    panneau.pack(fill="both", expand=True)
    cadres = ttk.Frame(panneau)
    cadres.pack(fill="both", expand=True)
    ttk.Label(cadres, text="Photographie originale", image=vignette(photo.image), compound="top").pack(side="left", expand=True)
    apercu_source = ttk.Label(cadres, text="Visage à examiner", image=vignette(source), compound="top")
    apercu_source.pack(side="left", expand=True)
    apercu = ttk.Label(cadres, text="Aucun candidat", compound="top")
    apercu.pack(side="left", expand=True)
    original_reference = ttk.Label(cadres, text="Photographie de référence", compound="top")
    original_reference.pack(side="left", expand=True)
    texte = tk.StringVar(value=avertissement + f"Moyenne des similarités cosinus. Seuil {seuil:g}, marge {marge:g}.")
    ttk.Label(panneau, textvariable=texte, wraplength=800).pack()
    selection = tk.StringVar()
    liste = ttk.Combobox(panneau, state="readonly", textvariable=selection,
                         values=[f"{i + 1}. {c.personne} — {c.score:.4f}" for i, (c, _) in enumerate(vues)])
    liste.pack(fill="x", pady=5)
    coordonnees = ttk.Frame(panneau)
    coordonnees.pack(fill="x")
    champs = []
    for libelle, valeur in zip(("x", "y", "largeur", "hauteur"), cadre, strict=True):
        ttk.Label(coordonnees, text=libelle).pack(side="left")
        entree = ttk.Entry(coordonnees, width=6)
        entree.insert(0, str(valeur))
        entree.pack(side="left", padx=3)
        champs.append(entree)

    def corriger():
        try:
            nouveau = tuple(int(champ.get()) for champ in champs)
            image = _decoupe(photo, nouveau)
        except ValueError:
            messagebox.showerror("Cadre invalide", "Indiquez un cadre entier à l'intérieur de l'image.")
            return
        cadre_actuel[0] = nouveau
        apercu_source.configure(image=vignette(image))
        if nouveau != cadre:
            liste.set("")
            liste.configure(state="disabled")
            apercu.configure(text="Comparaison indisponible", image="")
            original_reference.configure(image="")
            texte.set(texte_cadre_corrige(recalcul))
            if recalcul:
                bouton_recalcul.configure(state="normal")
        else:
            bouton_recalcul.configure(state="disabled")
            liste.configure(state="readonly")
            if vues:
                liste.current(0)
                actualiser()

    ttk.Button(coordonnees, text="Corriger le cadre", command=corriger).pack(side="left", padx=5)

    def recalculer():
        choix.append(ChoixRevue("", "recalculer", "", False, cadre_actuel[0]))
        racine.destroy()

    bouton_recalcul = ttk.Button(coordonnees, text="Recalculer pour ce cadre", command=recalculer, state="disabled")
    bouton_recalcul.pack(side="left", padx=5)

    def actualiser(_event=None):
        i = liste.current()
        if i < 0:
            return
        candidat, portrait = vues[i]
        apercu.configure(text=f"Portrait de référence · {candidat.personne}", image=vignette(portrait))
        original_reference.configure(image=vignette(candidat.photo.image))
        texte.set(avertissement + texte_candidat(candidat, seuil, marge))

    liste.bind("<<ComboboxSelected>>", actualiser)
    motif = ttk.Entry(panneau)
    ttk.Label(panneau, text="Justification de la décision").pack(anchor="w")
    motif.pack(fill="x")
    boutons = ttk.Frame(panneau)
    boutons.pack(pady=8)
    saisie = ttk.Entry(panneau)
    ttk.Label(panneau, text="Identifiant de personne pour une identification manuelle").pack(anchor="w")
    saisie.pack(fill="x")

    def terminer(decision):
        i = liste.current()
        if i < 0 or not motif.get().strip():
            messagebox.showerror("Décision incomplète", "Sélectionnez un candidat et indiquez une justification.")
            return
        choix.append(ChoixRevue(vues[i][0].personne, decision, motif.get().strip()))
        racine.destroy()

    for libelle, decision in (("Accepter", "accepte"), ("Rejeter", "rejete"), ("Indéterminé", "indetermine")):
        ttk.Button(boutons, text=libelle, command=lambda d=decision: terminer(d)).pack(side="left", padx=4)

    def identifier_manuellement():
        if not saisie.get().strip() or not motif.get().strip():
            messagebox.showerror("Décision incomplète", "Indiquez une personne et une justification.")
            return
        choix.append(ChoixRevue(saisie.get().strip(), "accepte", motif.get().strip(), True, cadre_actuel[0]))
        racine.destroy()

    ttk.Button(boutons, text="Identifier manuellement", command=identifier_manuellement).pack(side="left", padx=4)
    if vues:
        liste.current(0)
        actualiser()
    racine.mainloop()
    return choix[0] if choix else None


def revoir_groupe(zones: list[tuple[str, Photo, tuple[int, int, int, int]]]) -> list[tuple[str, str]]:
    """Affiche un groupe et permet d'en exclure une zone, sans propager de nom."""
    if not 2 <= len(zones) <= 30:
        raise ValueError("La revue accepte entre 2 et 30 zones à la fois")
    _exiger_affichage_local()
    import tkinter as tk
    from tkinter import messagebox, ttk

    from PIL import ImageTk

    racine = tk.Tk()
    racine.title("Revue locale d'un groupe de visages")
    cadre = ttk.Frame(racine, padding=10)
    cadre.pack(fill="both", expand=True)
    images = []
    for i, (_, photo, rectangle) in enumerate(zones):
        image = _decoupe(photo, rectangle)
        image.thumbnail((120, 120))
        image_tk = ImageTk.PhotoImage(image, master=racine)
        images.append(image_tk)
        ttk.Label(cadre, text=f"Visage {i + 1}", image=image_tk, compound="top").grid(row=i // 6, column=i % 6)
    choix = tk.StringVar()
    liste = ttk.Combobox(racine, textvariable=choix, state="readonly",
                         values=[f"Visage {i + 1}" for i in range(len(zones))])
    liste.pack(fill="x", padx=10, pady=5)
    resultat: list[tuple[str, str]] = []

    def exclure():
        i = liste.current()
        if i < 0:
            messagebox.showerror("Sélection absente", "Sélectionnez le visage à exclure.")
            return
        resultat.extend((zones[i][0], zone[0]) for j, zone in enumerate(zones) if i != j)
        racine.destroy()

    ttk.Button(racine, text="Exclure le visage sélectionné de ce groupe", command=exclure).pack(pady=5)
    ttk.Button(racine, text="Conserver le groupe sans identification", command=racine.destroy).pack(pady=5)
    racine.mainloop()
    return resultat


def confirmer_diff(diff: str, avertissements: list[str]) -> bool:
    """Affiche le diff localement et exige un accord distinct sur la modification."""
    _exiger_affichage_local()
    import tkinter as tk
    from tkinter import ttk

    racine = tk.Tk()
    racine.title("Approbation du rattachement")
    racine.geometry("900x650")
    texte = tk.Text(racine, wrap="word")
    texte.pack(fill="both", expand=True, padx=10, pady=10)
    texte.insert("1.0", diff + "\n\n" + "\n".join(avertissements))
    texte.configure(state="disabled")
    resultat = [False]

    def approuver():
        resultat[0] = True
        racine.destroy()

    boutons = ttk.Frame(racine)
    boutons.pack(pady=8)
    ttk.Button(boutons, text="Approuver et appliquer ce diff", command=approuver).pack(side="left", padx=6)
    ttk.Button(boutons, text="Annuler", command=racine.destroy).pack(side="left", padx=6)
    racine.mainloop()
    return resultat[0]
