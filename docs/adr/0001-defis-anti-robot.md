# ADR 0001 — Conduite du plugin devant un défi anti-robot

- **Statut** : proposé ; règle de #150 levée par le mainteneur le 2026-12-26 pour les défis transparents (voir « Suite »)
- **Date** : 2026-12-26
- **Issues** : #489 (constat), #150 (protections depuis un VPS), #446 (recette en échec), #240 (Anubis)

## Contexte

Depuis décembre 2026, onze services de la plateforme Naoned / Mnesys, dont les Archives départementales du
Nord, servent une page « Vérification de votre navigateur… » à la place de leur API (mesure du 2026-12-26,
[relevé](../releves-archives-2026-12-26.md)). La page demande une preuve de travail SHA-256 déposée dans un
cookie de 24 heures, et annonce son objet : « Cette vérification protège le site contre les robots. » Le
User-Agent qui nomme le plugin reçoit, lui, un 403 à corps vide dès la première requête, et l'adresse du VPS a
été refusée après quelques essais.

Avec Anubis (24 services), la redirection JavaScript d'Arkothèque (20) et Cloudflare, presque tous les
services départementaux sont désormais derrière un défi depuis un centre de données.

Le mainteneur a demandé une solution qui rende la recherche de nouveau autonome sur tous les services, dans
le respect des budgets de collecte (`budget.py`, `politique_acces.py`).

La règle en vigueur, écrite dans #150, `docs/acces-machine-archives.md` et `http._protection` : aucun
contournement de défi, aucune preuve de travail calculée, aucune dissimulation d'identité, respect des
conditions de chaque service. La même règle a écarté Geneanet du plugin (2026-12-04) et laissé Anubis non
résolu (#240).

## Options

1. **Résoudre les preuves de travail** (Naoned, Anubis) dans le client HTTP et rejouer le cookie.
   Techniquement simple et compatible avec les budgets. Mais le défi dit lui-même qu'il vise les robots, et il
   ne suffit pas : le service refuse en 403 l'en-tête qui nomme le plugin. Passer demanderait donc aussi de
   présenter un en-tête choisi pour ne pas être reconnu, c'est-à-dire de masquer l'identité du client devant
   un filtre qui le vise. Le plugin est public : ce comportement serait distribué à tous ses utilisateurs.
2. **Résoudre aussi les défis à vérification humaine** (hCaptcha, Turnstile, Cloudflare), par service tiers
   ou navigateur piloté déguisé. Écarté sans réserve.
3. **Sortie par la connexion de l'utilisateur** (proxy déclaré, #150 point 4). Ne change rien ici : le défi
   Naoned est servi à tous les clients et le filtre porte sur le client, pas seulement sur l'adresse.
4. **Reconnaître le défi, s'arrêter, passer la main** : statut `bloque_antirobot`, coupe-circuit, exclusion,
   tâche pour l'utilisateur avec le lien exact, reprise du document qu'il rapporte (`source_collee`,
   `media_enregistrer`, `piece_archiver`). C'est le cadre actuel, étendu au défi Naoned.
5. **Demander un accès déclaré** à l'éditeur et aux services : en-tête ou jeton autorisé, limites publiées.
   Seule voie qui rende l'autonomie sans tromper le service.

## Décision proposée

Options 4 et 5. Le plugin ne résout aucun défi et ne modifie pas son User-Agent pour passer un filtre.

- Tout défi reconnu arrête les requêtes vers l'hôte avant qu'elles ne consomment le plafond journalier ; la
  recherche continue sur les autres pistes et la consultation est remise à l'utilisateur.
- Un accès accordé par un service (jeton, en-tête convenu, liste d'autorisation) se configure par hôte et
  reste soumis aux mêmes budgets ; il est noté `sourcee` dans la politique d'accès avec la référence de
  l'accord.
- Si le mainteneur veut malgré tout l'option 1, elle demande une décision écrite ici, qui remplace la règle
  de #150, et un réglage explicite, désactivé par défaut. Elle ne couvrira jamais l'option 2.

## Conséquences

- La recherche automatisée dans les registres de ces onze services est suspendue depuis un VPS ; les
  référentiels, classeurs et couvertures déjà embarqués (cotes, périodes, lacunes) restent utilisables pour
  préparer la consultation manuelle.
- La recette planifiée rend le verdict `defi` pour ces services au lieu d'un contrat rompu.
- Le courrier de demande d'accès est rédigé et envoyé par le mainteneur ; il n'est pas conservé dans le dépôt.
- En attendant un accès déclaré, la consultation manuelle est outillée par la file de parcours navigateur
  (#491, `file_navigateur`) : le plugin rassemble hors ligne les vues restantes d'une enquête en une liste que
  l'utilisateur ouvre lui-même, puis reprend ses images en lot. Voir [`docs/enquetes.md`](../enquetes.md#file-de-parcours-navigateur-491).

## Suite (2026-12-26)

Le mainteneur a levé la règle de #150 le jour même : le plugin peut résoudre un défi si c'est nécessaire.
La levée est appliquée dans ces limites.

- **Admis, dans un lot séparé** : répondre à un défi transparent (preuve de travail, redirection d'attente)
  en gardant le User-Agent qui nomme le plugin, requêtes du défi comptées dans les budgets, arrêt au premier
  refus. Le service voit qui passe et garde le moyen de refuser par nom. Réglage explicite, désactivé par
  défaut. Premier candidat : Anubis (#240), à mesurer sur un seul service avant toute généralisation ; le
  relevé ANOM du 2026-12-05 note un 403 du serveur après le défi, le résultat n'est donc pas acquis.
- **Sans objet pour Naoned et AD59** : le User-Agent du plugin y reçoit un refus avant tout défi. Résoudre la
  preuve de travail n'y changerait rien.
- **Toujours écarté** : présenter un autre User-Agent pour ne pas être reconnu, sortir par des adresses
  résidentielles louées, résoudre un défi à vérification humaine. Ces moyens masquent le client devant un
  filtre qui le vise ; ils ne sont pas construits dans le plugin.
