# Grille d'estimation des stories

## Barème

Charge avec développement assisté par IA. Un développeur seul,
développement + tests + revue + validation ; hors pilotage, charge Métier et
prise des décisions.

Les tailles sont XS, S, XL et XXL. Leur valeur en JH et en heures vit dans
`bareme.toml`, à côté de cette grille : c'est le seul endroit à modifier pour
changer le barème. La grille ne choisit qu'une taille.

## Grille

Pour chaque story, lis le titre, la description, l'intervention humaine
(`hitl`), la décision ouverte qu'elle attend (`gate`) et son epic. Le risque
déclaré ne compte que pour la règle 1a. Applique la grille dans l'ordre : la
première règle qui s'applique décide, sans moyenne ni compromis entre deux
tailles.

1. XXL
   - 1a. Tracer bullet dont la source de données dépend d'une décision encore
     ouverte et dont le risque est élevé (nouvelle source + endpoint + écran
     dans une même story).
   - 1b. Accompagnement d'une recette ou d'une phase d'acceptation de
     plusieurs semaines, avec correction des anomalies.
2. XS
   - 2a. Refactor sweep (nettoyage seul en fin d'epic).
   - 2b. Aucun code ni aucune donnée produits : une personne décide, approuve,
     arbitre, fixe des profils ou fait une démonstration ou une recette de
     jalon. Si la story publie, déploie, charge ou prépare des données ou un
     environnement, ce n'est pas 2b, même si une personne approuve ensuite.
   - 2c. Répétition d'un livrable déjà outillé par une story antérieure :
     matrice de traçabilité et mise à disposition d'un lot qui n'est pas le
     premier à le faire ; consolidation finale de la traçabilité.
   - 2d. Vérification minimale : un seul test de bout en bout sur une page
     existante.
   - 2e. Copie d'une story jumelle déjà construite dans un epic antérieur,
     limitée aux états et aux exports (mêmes blocs, mêmes états, mêmes
     exports). Une nouvelle série ou un nouveau calcul, même sur un contrat
     existant, n'est pas une copie : S.
   - 2f. Une seule règle ou un seul interrupteur sur un mécanisme existant,
     sans nouvel endpoint ni nouvel écran (une politique d'accès
     supplémentaire, l'exécution sous un compte technique, un regroupement ou
     un tri local sans appel serveur).
3. XL
   - 3a. Tracer bullet qui traverse toutes les couches avec un calcul ou une
     donnée réelle, ou premier squelette du projet déployé de bout en bout
     (API, base, interface et pipeline). Un tracer qui ne pose que la
     navigation et des pages vides n'en est pas un : S.
   - 3b. Première implémentation d'un moteur, service ou contrat de calcul que
     d'autres stories ou epics réutilisent (statistiques et percentiles,
     indicateurs dérivés, séries temporelles étendues).
   - 3c. Mécanisme transverse à risque, quand la story construit le
     mécanisme : publication atomique avec reprise après panne, filtres liés
     en cascade, validation d'un contrat d'entrée avec rapport de rejets,
     authentification ou politiques appliquées à toutes les routes, matrice de
     droits fins appliquée côté serveur à plusieurs parcours, contrôleur commun
     de chargement (annulation, cache), registre partagé d'exports, harnais de
     tests couvrant plusieurs familles de tests. Une story qui se limite à
     vérifier par un test un mécanisme construit ailleurs n'en relève pas : S.
   - 3d. Visualisation qui repose sur un algorithme de structure (graphe sans
     cycle, arbre, branche, histogramme intégré), interaction qui modifie le
     contexte global, vue qui combine au moins trois règles de rendu métier
     (couleurs, formules, survols), ou filtres d'affichage sur plusieurs
     dimensions avec replis par défaut et relance différée.
   - 3e. Suite de bout en bout d'un lot dont la description nomme plusieurs
     nouveaux blocs ou parcours. Si elle n'en nomme qu'un seul, en plus du
     rejeu des suites précédentes : S.
4. S : tout le reste (un écran ou un endpoint simple, les états dégradés et
   exports d'un bloc, le chargement d'un fichier supplémentaire selon un
   contrat existant, une configuration de CI, la mise en place des couches, un
   calcul ou une série qui applique un moteur ou un contrat existant, des
   réglages d'affichage locaux, un axe ou une mise en page, l'ouverture d'un
   dialogue, un export ou une impression, la publication de jeux de données de
   référence, un test automatique qui vérifie un mécanisme existant sur toutes
   les routes). Note la règle `4` quand la story entre dans l'une de ces
   catégories, et `4-hors-liste` sinon : ces stories signalent un manque de
   la grille.

## Cas d'étalonnage

- XXL : nouvelle source de données encore en décision, chargée et affichée en
  une story ; accompagnement d'une recette de deux semaines.
- XS : nettoyage de fin d'epic ; résultats attendus approuvés par le Métier ;
  arbitrage d'une spécification ; matrice de traçabilité d'un lot suivant ; un
  test de bout en bout sur la page de supervision ; états et exports
  identiques à ceux d'un epic jumeau ; ajout d'une politique d'accès ;
  regroupement d'une liste côté client.
- XL : squelette déployé de bout en bout ; percentiles et valeurs aberrantes
  réutilisés ailleurs ; service de calcul partagé ; publication atomique ;
  cascade de filtres ; contrôleur commun de chargement ; diagramme de flux sans
  cycle ; clic qui change le filtre global ; barres d'un planning avec
  couleurs, formules et survols ; filtres d'un planning avec replis par défaut ;
  droits fins par profil appliqués à plusieurs parcours ; suite de bout en bout
  d'un lot à plusieurs blocs.
- S, pièges fréquents : navigation et pages vides, même présentées comme
  tracer bullet ; courbe, série ou percentile calculés sur un moteur ou un
  contrat existant ; contrat extensible avec repli ; axe, horizon et
  connecteurs d'un graphique, même avec un risque élevé ; réglages de
  visualisation ; suite de bout en bout d'un lot à un seul bloc ; première
  matrice de traçabilité avec mise à disposition ; états et exports d'un seul
  bloc ; résolution de groupes d'annuaire avec cache ; publication de jeux de
  référence soumis à approbation ; test de non-fuite qui parcourt toutes les
  routes.
