# Plan des deux documents HTML AWS Ground Station

## Règle de rédaction
- 2026-12-16 : Ne pas rendre compte des passages en tant qu'événements (ni numéro, ni date, ni récit). L'architecture peut être décrite précisément. Les informations issues des passages peuvent servir d'exemples (ordres de grandeur, méthode de répétition générale, facture type), sans citer le passage. Ces exemples sont introduits par « à titre d'exemple » et étiquetés [retour d'expérience].
- Étiquettes : [retour d'expérience] (exemple tiré de l'exploitation, sans citer le passage), [notre architecture] (notre conception), [AWS] (fait public AWS, source citée), [tiers] (fait public d'un tiers, source citée). [non vérifié] reste réservé aux affirmations non confirmées.
- Cas d'usage (exigence modifiée) : opérateur utilisant Ground Station uniquement ou opérateur hybride (Ground Station + ses propres stations ou celles d'un tiers).


Langue : français (comme `documentation requirements.md`). Les termes techniques restent en anglais quand c'est l'usage (contact, mission profile, dataflow endpoint).

Statut : les deux documents HTML sont rédigés ; le tableau de couverture (section 5) est complété avec les identifiants de section réels (D1 = document-1.html, D2 = document-2.html).

Fichiers de sortie (fixes) : `docs/presentations/document-1.html`, `docs/presentations/document-2.html`. Répertoire d'assets : `docs/presentations/assets/` (images awsdac du diagramme de flux synchrone).

## 0. Principes

- Public : connaît les satellites, débutant AWS. Chaque notion AWS (région, VPC, S3, EC2, EventBridge, KMS, IAM, CloudFormation, Step Functions, etc.) est expliquée en une phrase au premier usage, via un encadré « AWS en clair ». Pas de glossaire seul en fin de document : l'explication est dans le sous-bloc.
- Chaque sous-bloc est autonome : un `<section id="...">` avec un titre, un « message clé » (1 phrase, en tête), le corps, et une ligne « Sources ». Cela permet de dériver une diapositive par sous-bloc plus tard (PowerPoint).
- Pertinence avant réutilisation : le deck v16 sert de réservoir, pas de squelette. Tout fait repris est revérifié contre les docs du dépôt (le deck date du 2026-11-19).
- Distinguer partout : fait public AWS (cité par URL), constaté en conditions réelles `[retour d'expérience]`, non vérifié `[non vérifié]` (applicable pour les deux documents HTML). Ne jamais transformer un `[non vérifié]` en fait.
- Hors périmètre (liste « peu d'intérêt ») : chaîne de traitement image (VIIRS, CSPP, SatDump, rendu), imagerie. Au plus une phrase pour situer, jamais un sous-bloc.
- Style : reprendre `docs/UPLINK_AWS_VS_KSAT.html` et `docs/uplink-and-digital-twin.html` (variables CSS `--ink --muted --line --bg-soft --accent`, `max-width: 1100px`, tableaux à bordure fine, `code` sur fond doux). HTML autonome, CSS inline, pas de JS obligatoire, images en fichiers relatifs `assets/`. Table des matières en tête, ancres stables, impression correcte.
- Accessibilité : `lang="fr"`, hiérarchie h1/h2/h3, `alt` sur chaque image, tableaux avec `<th scope>`, pas d'information portée par la seule couleur.
- Date de relevé affichée en tête de chaque document ; les chiffres volatils (tarifs, nombre de sites, statut des satellites) portent la date de vérification.

## 1. Analyse d'adéquation du deck v16 (53 diapositives lues, images extraites)

Légende : OK = reprise du fond après revérification ; ADAPT = idée reprise, contenu à réécrire ; HORS = hors périmètre ; OBSOLÈTE = informations périmées ou dépassées.

| Diapos v16 | Contenu | Verdict | Destination / raison |
|---|---|---|---|
| 1-2 | Titre, résumé (CAPEX 10-50 M$, 2-3 ans) | ADAPT | 1.1. Les ordres de grandeur CAPEX viennent d'une source non citée dans le dépôt : à sourcer ou retirer |
| 3-5 | Missions d'un opérateur (TT&C, contrôle d'orbite), pourquoi planifier (LEO 8-12 min, 3-6 passes/jour) | OK | 1.1 et 1.2. Public sachant : réduire à un encadré |
| 6 | Modèles d'exploitation hybride / stationless (Capella, HawkEye 360) | ADAPT | 1.3 (hybridation) et 1.9 (clients). Citations clients à revérifier |
| 7-8 | Positions des stations, gap haute latitude, partenariat KSAT juil. 2025, références | OK | 1.2 (couverture en latitude), 1.9 (partenariats). Sources déjà citées sur 8 |
| 9 | Chiffrement en couches (RF, TRANSEC/COMSEC, KMS) | ADAPT | Doc 2.6. À recroiser avec `UPLINK_AWS_VS_KSAT.md` (annexe SDLS) et `SYNC_PIPELINE.md` |
| 10 | Concurrents, « Azure Orbital retiré fin 2024 » | ADAPT | 1.10. Affirmation à vérifier en source primaire avant reprise |
| 11 | Roadmap : Agent v2 (mars 2024), éphémérides client (juil. 2024)... | ADAPT | 1.11. Vérifier chaque ligne ; ajouter 2025-2026 (KSAT, Skynopy, digital twin) |
| 12, 17 | Cartes des stations / réseau 11 sites | OK | 1.2. Images `v16_slide12_1.png`, `v16_slide17_1.png` : vérifier la liste des sites contre la Price List API (11 sites tarifés confirmés dans `SKILL.md`) |
| 13-16 | Défi, définition, réseau mondial | ADAPT | 1.1, 1.2 |
| 18 | Satellites supportés, PBS, arrêt de S-NPP | ADAPT | 1.12 (satellites publics). AWS documente 4 PBS ; NOAA-21 nécessite un onboarding spécifique. Le « S-NPP arrêt » est à vérifier |
| 19-20 | Contact = unité de facturation, PRE-PASS/PASS/POST-PASS | OK | 2.3 (flux, résa/acquisition) |
| 21-22 | Mission profile, schéma des flux, doc officielle (images 21_1, 22_1, 22_2) | OK | 1.6, 2.2. Images à réexaminer pour droits (captures de doc AWS) : privilégier nos diagrammes `docs/diagrams/*.yaml` |
| 23-26 | Planifier, cycle de vie d'un contact, console (images 24_1, 25_1, 26_1-3) | ADAPT | 2.3. Le dépôt apporte le mur de 7 jours, `ListContacts`, masque ~10 deg `[retour d'expérience]` |
| 27 | TLE, sources | ADAPT | 2.5 (éphémérides). Compléter : PBS = éphéméride gérée par AWS (Space-Track), `CreateEphemeris` pour les autres |
| 28 | Mission profile et dataflow | OK | 2.2 |
| 29 | Digital twin | ADAPT | 1.12 et 2.7. Compléter avec `DIGITAL_TWIN_ONBOARDING_REQUEST.md` et `uplink-and-digital-twin.html` |
| 30-33 | Use cases scientifique / opérateur / comparaison | ADAPT | 1.4, 1.5. Réécrire avec sources publiques |
| 34-38 | Réseau POC vs production, schémas réseau (images 36_1, 38_1) | ADAPT | 2.2 (interconnexion). Mode « GS Agent » majoritaire dans le deck ; notre voie synchrone passe par le dataflow endpoint DTLS |
| 39 | GS Agent vs Dataflow Endpoint | OBSOLÈTE | Informations périmées. Le DDX (application dataflow endpoint) est obligatoire en synchrone ; flux DTLS 1.2. À réécrire avec `SYNC_PIPELINE.md`, `DDX_AMI_INSPECTION.md` |
| 40 | Dimensionnement EC2 c6i.24xlarge | ADAPT | 2.2 si besoin (DigIF). Un récepteur synchrone peut utiliser une instance EC2 légère |
| 41-44 | Chaîne VIIRS, SatDump, précisions pratiques | HORS | Liste « peu d'intérêt ». Seuls faits réutilisables (hors imagerie) : NOAA-20 en narrowband, 43-59 Go par passe DigIF |
| 45-47 | Tarification, estimation POC 3 mois | OBSOLÈTE / ADAPT | 1.8. Tarifs par site depuis le 2026-09-01 ($10/$22 ; $15/$25 à Alaska, Dubbo, Hawaii, Punta Arenas). Exemple : 12 minutes factureées 120 USD au tarif étroit. Le POC 3 mois est une affaire interne : HORS |
| 48-50, 52 | Stratégie POC 3 phases, next steps, points clés | HORS / ADAPT | Spécifique au projet. Seule la logique « digital twin d'abord » est reprise (1.12) |
| 51 | Tableau de bord QuickSight (image 51_1.jpg, 400 Ko) | ADAPT | 2.4 (monitoring), seulement comme illustration. Vérifier que la capture ne contient pas de données client |

Constats d'ensemble : (1) le deck est centré sur l'asynchrone/imagerie ; les documents attendus sont centrés sur le service, la souveraineté, les interfaces et le synchrone. Environ 40 % des diapositives sont hors périmètre ou obsolètes. (2) Rien dans le deck sur : niveau de couverture chiffré par latitude, procédure d'ajout d'un satellite public (le dépôt la détaille), logiciels métier AWS et standards (CCSDS, VITA 49), chiffrement de la charge utile par le client, hybridation, cloud au pied des antennes, SLA, CVE. Tout cela est à rédiger.

## 2. Document 1 : présentation générale

Titre de travail : « AWS Ground Station : présentation générale du service ».

Sous-blocs (id de section en `code`). Format de chaque ligne de description : (a) puces d'exigence couvertes, (b) diapos v16, (c) sources dépôt, (d) contenu nouveau / recherche.

### 1.0 `resume` Résumé et mode d'emploi
- Message clé : ce que le service fait (antennes à la minute, bidirectionnel en bande S/X, plusieurs modes d'interaction), pour qui, et la limite PBS (pas d'uplink vers un satellite à diffusion publique ; l'uplink est possible pour un satellite onboardé par son opérateur).
- (a) Présentation générale, public. (b) 2, 52. (c) `README.md`, `SKILL.md`. (d) Rédiger à la fin.

### 1.1 `presentation` Présentation générale et AWS en clair
- Message clé : une antenne louée à la minute, relevant d'un compte cloud ; les données arrivent directement dans AWS.
- (a) Présentation générale ; audience (vulgariser). (b) 1, 3-5, 13-16. (c) `ARCHITECTURE.md`, `GLOSSARY.md`. (d) Encadré « AWS en clair » : compte, région, S3, EC2, VPC, IAM, EventBridge. Sourcer l'argument CAPEX (R1).

### 1.2 `fonctionnalites` Fonctionnalités, niveaux de service et couverture par latitude
- Message clé : 11 sites à moyenne latitude ; pas de site AWS propre en haute latitude (Svalbard), d'où KSAT.
- (a) Fonctionnalités, niveaux de service ; « préciser le niveau de couverture (par latitude) ». (b) 7, 12, 16, 17. (c) `UPLINK_AWS_VS_KSAT.md` (comparatif), `SKILL.md` (liste des sites tarifés). (d) Tableau site / latitude / région AWS de rattachement / capacités (downlink, uplink, bande S/X, digital twin). Calculer l'accès par latitude : durée de visibilité d'une orbite polaire vs inclinée selon latitude du site (calcul SGP4 déjà dans `scripts/plan_pass.py`, à réutiliser en lecture). Définir « niveaux de service » : sans ambiguïté, c'est (i) on-demand vs réservé, (ii) narrowband vs wideband, (iii) downlink seul vs uplink+downlink, (iv) asynchrone DigIF vs synchrone demod/decode (R2). Carte : refaire à partir de la liste vérifiée (R3).

### 1.3 `hybridation` Stratégies d'hybridation des opérateurs et cloud au pied des antennes
- Message clé : peu d'opérateurs tout-AWS ; la plupart combinent leurs stations, des réseaux partenaires et AWS.
- (a) Intérêt hybridation ; cloud au pied des antennes pour opérateurs non-fournisseurs de cloud. (b) 6, 32. (c) `UPLINK_AWS_VS_KSAT.md` section « Choosing », `ARCHITECTURE_REFINEMENT.md`. (d) Modèles : on-prem seul, hybride, stationless, GSaaS multi-fournisseurs. « Cloud au pied des antennes » : AWS Outposts / edge sur site d'antenne ? Recherche pure (R4). Ne pas affirmer sans source.

### 1.4 `usages-scientifique` Cas d'usage : scientifique
- Message clé : un satellite public, aucune licence radio à obtenir, des données en quelques minutes dans S3.
- (a) Cas d'usage scientifique ; échanges synchrones downlink. (b) 31, 20-26. (c) `articles/article-8`, `SYNC_PIPELINE.md`. (d) Deux flux : asynchrone (S3) et synchrone (UDP via DTLS). Cas Météosat : voir 1.4b.

### 1.4b `usages-meteo` Cas d'usage : satellite météo européen (downlink seul)
- Message clé : cas à évaluer, aucun satellite européen n'est dans la liste PBS d'AWS.
- (a) « Si downlink seulement, l'envisager pour un satellite météo européen type Météosat ». (b) none. (c) `SATELLITES_PBS_AND_UPLINK.md`. (d) Recherche : Meteosat/MTG diffusent par liaison de diffusion (HRIT/LRIT, GEO, EUMETCast) : ce n'est pas du LEO ; couverture AWS géostationnaire ? Satellites européens polaires MetOp en direct broadcast (HRPT, bande L) : faisabilité AWS non établie. Conclure par un tableau « faisable / à demander / non » avec sources (R5).

### 1.5 `usages-operateur` Cas d'usage : opérateur utilisant Ground Station uniquement ou opérateur hybride (Ground Station + ses propres stations ou celles d'un tiers)
- Message clé : (a) opérateur sans station propre, tout via AWS GS + partenaires ; (b) hybride combinant AWS avec stations propres et/ou réseau tiers.
- (a) Opérateur utilisant Ground Station uniquement ou opérateur hybride (Ground Station + ses propres stations ou celles d'un tiers). (b) 6, 32, 33. (c) `UPLINK_AWS_VS_KSAT.md`, `uplink-and-digital-twin.html`. 

### 1.6 `architecture-fonctionnelle` Architecture fonctionnelle
- Message clé : cinq fonctions : planifier, pointer, recevoir, router, stocker.
- (a) Architecture fonctionnelle. (b) 20-26, 28. (c) `ARCHITECTURE.md` (« The cinematic »), `docs/diagrams/architecture.yaml`. (d) Schéma fonctionnel neutre (sans noms de ressources), contact, mission profile, config, dataflow endpoint group.

### 1.7 `architecture-technique` Architecture technique
- Message clé : la même antenne alimente deux chemins ; le choix est un paramètre du mission profile.
- (a) Architecture technique ; vision SI (flux, échanges tiers) ; services AWS connexes. (b) 21, 22, 34-38, 40. (c) `ARCHITECTURE.md`, `SYNC_PIPELINE.md`, `ARCHITECTURE_REFINEMENT.md`, `docs/diagrams/*.yaml` (8 diagrammes). (d) Principe « converger tôt » ; services connexes (S3, EventBridge, Step Functions, Batch, KMS, CloudWatch, SNS) avec explication en une phrase chacun. Rendre les diagrammes avec la compétence `render-awsdac-diagram` si des PNG manquent.

### 1.8 `offre-tarif-sla` Offre, tarif, SLA
- Message clé : on paie à la minute et par site ; l'antenne domine le coût.
- (a) Offre, tarif, SLA. (b) 45-47. (c) `SKILL.md` (Price List API). (d) Tarifs on-demand par site (date 2026-09-01), réservé sur devis, arrondi à la minute supérieure, contacts FAILED non facturés `[retour d'expérience, non garanti par AWS]`. SLA : recherche. Existe-t-il un SLA publié pour Ground Station ? (R6) Ne pas confondre avec les « Service Terms ». Frais de licence par site sur devis.

### 1.9 `clients-integrations` Clients connus, intégrations, partenariats
- Message clé : clients publics, partenariat KSAT (juillet 2025) et autres GSaaS.
- (a) Clients connus, intégrations ; partenariats (ex : KSAT). (b) 6, 8, 10. (c) `UPLINK_AWS_VS_KSAT.md`. (d) Recherche : clients nommés dans les communiqués AWS (Capella, HawkEye 360, etc.), Skynopy janv. 2026, KSAT. Intégrations : logiciels métier AWS et préconisés (voir 1.9b) (R7).

### 1.9b `logiciels-standards` Logiciels métier fournis ou préconisés, et respect des standards
- Message clé : AWS fournit le transport et un agent ; le métier (démodulation, décodage, traitement) vient de logiciels tiers ou de logiciels libres.
- (a) Logiciels métier AWS et préconisés ; respect des standards d'interaction satellite. (b) 39, 43 (seulement pour citer l'existence de SatDump). (c) `SKILL.md`, `DDX_AMI_INSPECTION.md`, `SYNC_PIPELINE.md`, `GLOSSARY.md`, `articles/article-2`. (d) Inventaire : GS Agent, application dataflow endpoint (DDX), logiciels recommandés dans la doc AWS (RT-STPS, etc.), modems SDR tiers. Standards : CCSDS (trames, CADU, SDLS), VITA 49 (IQ), DTLS pour le transport. Où AWS suit les standards, où non (R8).

### 1.10 `concurrents` Concurrents
- Message clé : peu d'alternatives cloud intégrées, beaucoup de réseaux d'antennes.
- (a) Concurrents. (b) 10. (c) `UPLINK_AWS_VS_KSAT.md`. (d) KSAT, Leaf Space, ATLAS, SSC, Viasat... et statut d'Azure Orbital (R9, source primaire). Tableau : couverture, uplink, modèle de prix, intégration cloud.

### 1.11 `roadmap` Roadmap publique et vision du service
- Message clé : ce qu'AWS annonce, et ce que nous en faisons (usage interne / externe, interaction avec Leo).
- (a) Roadmap ; vision du développement du service. (b) 11. (c) `WORKSTREAMS.md`, `ARCHITECTURE_REFINEMENT.md`, `.kiro/specs/`. (d) Deux colonnes. « Leo » n'est défini dans aucun fichier lu : question au propriétaire (Q1). Vérifier les jalons AWS 2024-2026 (R10).

### 1.12 `prerequis` Éléments attendus pour fonctionner (satellites publics, principes du digital twin)
- Message clé : un compte, une région, un satellite onboardé, une configuration ; le digital twin permet de tout valider sans antenne.
- (a) Éléments attendus ; intérêt pour la liste des satellites publics et la procédure d'ajout. (b) 18, 27, 29, 49-50. (c) `SATELLITES_PBS_AND_UPLINK.md` (liste, procédure), `DIGITAL_TWIN_ONBOARDING_REQUEST.md`, `uplink-and-digital-twin.html`. (d) 4 PBS documentés par AWS ; NOAA-21 nécessite un onboarding spécifique ; procédure : questionnaire d'onboarding, licences gérées par AWS, délais par pays (45 jours Irlande à 9 mois+ Australie `UPLINK_AWS_VS_KSAT.md`). Principes du twin seulement : contacts synthétiques, mêmes événements, aucune donnée (R11 : disponibilité et limites actuelles).

### 1.13 `securite-actualite` Actualités CVE et attaques
- Message clé : surface d'attaque propre à ce service et incidents publics.
- (a) Ajouter actualités CVE/attaques. (b) none. (c) `ARCHITECTURE_REFINEMENT.md` section Security. (d) Recherche : CVE visant stations sol/CCSDS/SDR, attaques sur satellites (KA-SAT 2022), bulletins AWS pour Ground Station. Mettre la date de relevé ; à répartir : actualités en doc 1 (synthèse), détail technique en doc 2.6 (R12).

## 3. Document 2 : approfondissement

Titre de travail : « AWS Ground Station : souveraineté, interfaces, sécurité, digital twin ».

### 2.1 `souverainete` Cas d'usage : souveraineté
- Message clé : où sont stockées et traitées les données, qui peut les lire, qui peut les contraindre.
- (a) Souveraineté ; capacité de chiffrer la charge métier sans déléguer au cloud (non prioritaire). (b) 9 (partiel). (c) `ARCHITECTURE_REFINEMENT.md` (Security), `SKILL.md`. (d) Recherche : région de livraison (une antenne livre vers une région choisie), clés KMS gérées par le client (CMK), chiffrement côté client, loi extraterritoriale (CLOUD Act) : à présenter comme cadre sans avis juridique (R13). 

### 2.2 `interfaces-protocoles` Interfaces et interconnexion : protocoles
- Message clé : trois couches : RF numérisée (VITA 49), flux démodulé (UDP sur DTLS), fichiers (S3).
- (a) Interfaces, protocoles ; respect des standards. (b) 21, 22, 28, 35-39. (c) `SYNC_PIPELINE.md`, `articles/article-8`, `DDX_AMI_INSPECTION.md`, `SKILL.md`. (d) Encapsulation observée en conditions réelles : paquets VITA 49 type 3 (extension data), trames de 1 024 octets `[retour d'expérience]`. Réseau : sous-réseau, groupes de sécurité, pièges de route. Expliquer VPC et groupe de sécurité en clair.

### 2.3 `flux-reservation` Types de flux, réservation et acquisition des contacts
- Message clé : on réserve un contact (API), AWS déclenche des événements, les données suivent un des deux chemins.
- (a) Types de flux, résa/acquisition ; échanges synchrones downlink et uplink ; vision SI (flux, tiers). (b) 19-26. (c) `ARCHITECTURE.md`, `SYNC_PIPELINE.md`. (d) Flux : async DigIF, sync demod/decode, uplink (IQ à moduler soi-même). Réservation : `ListContacts` → `ReserveContact`, mur de 7 jours, masque ~10° `[retour d'expérience]`. Cycle PREPASS/PASS/POSTPASS via EventBridge.

### 2.4 `monitoring-control` Monitoring et contrôle
- Message clé : les événements d'un contact, les compteurs de réception et les alarmes suffisent à piloter une passe.
- (a) Monitoring/control. (b) 24, 51. (c) `SYNC_PIPELINE.md`, `SKILL.md` (statistiques REST DDX, alarmes), `SKILL.md` (alarmes). (d) Chaîne d'événements, métriques, alarmes (receiver ready), pièges (`chronySynchronized` trompeur). Image de tableau de bord : décision après vérification (R14).

### 2.5 `ephemerides-temps` Gestion des éphémérides et du temps
- Message clé : AWS fournit les éphémérides des satellites publics ; pour les autres, on les fournit, et le temps est celui d'Amazon Time Sync.
- (a) Éphémérides, temps. (b) 27. (c) `SKILL.md` (CreateEphemeris, Space-Track, chrony), `SATELLITES_PBS_AND_UPLINK.md`. (d) Formats : TLE, OEM ; fraîcheur ; compensation Doppler ; synchronisation horaire des récepteurs ; fuseaux (UTC). Vérifier les formats acceptés par `CreateEphemeris` (R15).

### 2.6 `securite-chiffrement` Sécurité : chiffrement dans les deux sens
- Message clé : le transport est chiffré (DTLS, TLS), les clés au repos sont chez le client ; la charge utile peut être chiffrée de bout en bout, mais AWS démodule en clair.
- (a) Chiffrement dans les 2 sens ; chiffrement de la charge métier sans déléguer. (b) 9, 39 (corriger). (c) `UPLINK_AWS_VS_KSAT.md` (TC pipeline, annexe A SDLS), `SYNC_PIPELINE.md`, `ARCHITECTURE_REFINEMENT.md`. (d) Downlink : RF → DTLS 1.2 vers DDX → KMS au repos. Uplink : IQ vers AWS (visibilité de l'opérateur cloud sur les commandes en clair avant modulation) ; SDLS côté client `[à vérifier dans l'annexe]`. Détail technique des CVE/attaques de 1.13 (R12).

### 2.7 `digital-twin` Éléments attendus : digital twin en profondeur
- Message clé : le digital twin est un banc de test du plan de contrôle, pas une simulation de signal.
- (a) Éléments attendus (digital twin plus en détail). (b) 29, 49. (c) `DIGITAL_TWIN_ONBOARDING_REQUEST.md`, `uplink-and-digital-twin.html`, `SKILL.md`. (d) Ce qui est testé, ce qui ne l'est pas (DTLS réel, débit réel), demande d'accès, démarrage à froid ~89 s, réponse HelloVerifyRequest en ~5 ms `[retour d'expérience]`.

### 2.8 `uplink` Uplink, Citizen-Band et satellites publics
- Message clé : l'uplink n'a presque pas de sens sur un satellite public ; il demande un satellite à soi.
- (a) « L'uplink a peu de sens pour un satellite public sauf par exemple Citizen-Band (à creuser) » ; échanges synchrones downlink et uplink. (b) none. (c) `SATELLITES_PBS_AND_UPLINK.md` partie 2 (« CB does not work with satellites », voix FM/SSB, AX.25), `UPLINK_AWS_VS_KSAT.md`. (d) Citizen-Band = radio CB (précisé par le propriétaire) : analogue réaliste = satellites radioamateurs ; AWS n'émet qu'en bande S.

## 4. Questions de recherche et questions au propriétaire

Recherche (R) :
- R1 Source des ordres de grandeur CAPEX (10-50 M$) et délais.
- R2 Définition publique des niveaux de service : on-demand vs réservé, bandes (S, X, UHF/VHF), wideband/narrowband ; SLA éventuel.
- R3 Liste officielle des sites, latitudes, régions de rattachement, capacités uplink ; nouveaux sites depuis nov. 2026.
- R4 « Cloud au pied des antennes » : offres AWS (Outposts, edge) ou partenaires pour un opérateur non-fournisseur de cloud.
- R5 Faisabilité d'un satellite météo européen (Météosat, MetOp) sur AWS Ground Station : orbite, bande, onboarding.
- R6 SLA publié par AWS pour Ground Station (et conditions).
- R7 Clients référencés publiquement ; partenaires GSaaS (KSAT, Skynopy) et leur périmètre.
- R8 Logiciels fournis ou préconisés par AWS (agent, DDX, RT-STPS...) ; conformité CCSDS / VITA 49 ; limites.
- R9 Statut d'Azure Orbital et paysage 2026 (sources primaires).
- R10 Jalons de roadmap AWS 2024-2026 (agent v2, éphémérides client, etc.), un par un.
- R11 Disponibilité actuelle et limites du digital twin.
- R12 CVE et attaques récentes (stations sol, CCSDS, SDR, DTLS ; KA-SAT) ; bulletins AWS.
- R13 Souveraineté : régions européennes, clés gérées par le client, cadre juridique à décrire sans avis.
- R14 Mesures et alarmes d'un contact ; capture de tableau de bord réutilisable.
- R15 Formats d'éphémérides acceptés et règles de fraîcheur.

Au propriétaire (Q) :
- Q1 Qui ou qu'est-ce que « Leo » (interaction avec Leo) ?
- Q3 (réglée) Citizen-Band = radio CB ; recherche en 2.8 et RESEARCH.md section 12.
- Q4 (réglée) Opérateur utilisant Ground Station uniquement ou hybride : défini dans la section 1.5.
- Q5 Quelle part du contenu « usage interne / externe » peut être publiée dans un document partagé ?
- Q6 Les captures de doc AWS du deck v16 (diapos 22, 26, 51) peuvent-elles être diffusées ?

## 5. Tableau de couverture des exigences

D1 = `document-1.html`, D2 = `document-2.html`. Les identifiants sont ceux des attributs `id` des sections.

| Exigence (documentation requirements.md) | Sous-bloc(s) | Statut |
|---|---|---|
| Présentation générale | D1 `resume`, `presentation` | couvert |
| Fonctionnalités, niveaux de service | D1 `fonctionnalites` | couvert |
| Cas d'usage scientifique | D1 `usages-scientifique`, `usages-meteo` | couvert |
| Opérateur utilisant Ground Station uniquement ou opérateur hybride (Ground Station + ses propres stations ou celles d'un tiers) | D1 `usages-operateur` | couvert |
| Architecture fonctionnelle | D1 `architecture-fonctionnelle` | couvert |
| Architecture technique | D1 `architecture-technique` | couvert |
| Offre, tarif, SLA | D1 `offre-tarif-sla` | couvert |
| Clients connus, intégrations | D1 `clients-integrations`, `logiciels-standards` | couvert |
| Concurrents | D1 `concurrents` | couvert |
| Roadmap | D1 `roadmap` | couvert |
| Éléments attendus (satellites publics, principes du digital twin) | D1 `prerequis` | couvert |
| Doc 2 : cas d'usage souveraineté | D2 `souverainete` | couvert (cadre juridique non étudié) |
| Interfaces et interconnexion : protocoles | D2 `interfaces-protocoles` | couvert |
| Types de flux, résa/acquisition des contacts | D2 `flux-reservation` | couvert |
| Monitoring/control | D2 `monitoring-control` | couvert |
| Éphémérides, temps | D2 `ephemerides-temps` | couvert |
| Sécurité : chiffrement dans les 2 sens | D2 `securite-chiffrement` | couvert |
| Éléments attendus (digital twin en profondeur) | D2 `digital-twin` | couvert |
| Audience : débutant AWS, vulgariser | D1 `presentation` et encadrés « AWS en clair » dans les deux documents | couvert |
| Niveau de couverture par latitude | D1 `fonctionnalites` | couvert |
| Liste des satellites publics et procédure d'ajout | D1 `prerequis` | couvert |
| Logiciels métier AWS, préconisés, standards | D1 `logiciels-standards` ; D2 `interfaces-protocoles` | couvert |
| Chiffrer la charge métier sans déléguer (pas la priorité) | D2 `souverainete`, `securite-chiffrement` | couvert |
| Roadmap publique et vision du service (interne/externe, Leo) | D1 `roadmap` | couvert (Leo = Amazon Leo, confirmé par le propriétaire le 2026-12-16) |
| Stratégies d'hybridation des opérateurs | D1 `hybridation` | couvert |
| Cloud au pied des antennes (opérateurs non-fournisseurs de cloud) | D1 `hybridation` | couvert |
| Partenariats (ex : KSAT) | D1 `clients-integrations` | couvert |
| Vision SI (flux, échanges avec un tiers) | D1 `architecture-technique` ; D2 `flux-reservation` | couvert |
| Services AWS connexes | D1 `architecture-technique` | couvert |
| Peu d'intérêt : chaîne de traitement image | aucun sous-bloc ; une phrase de cadrage en D1 `resume` et D2 `resume` | hors périmètre, minimal |
| Peu d'intérêt : imagerie ; intérêt pour échanges synchrones downlink/uplink | D2 `flux-reservation`, `uplink` | couvert |
| Uplink peu pertinent sur satellite public sauf Citizen-Band | D2 `uplink` | couvert (CB, radioamateurs, bande S d'AWS) |
| Downlink seul : satellite météo européen (Météosat) | D1 `usages-meteo` | couvert |
| Actualités CVE/attaques | D1 `securite-actualite` ; D2 `securite-cve` | couvert |
| Livrable : 2 présentations PowerPoint | non maintenant | différé |
## 6. Ordre de rédaction suggéré

1. Recherches R3, R6, R8, R9, R10 (alimentent le plus de blocs).
2. Doc 1 blocs 1.1 à 1.7, puis 1.8 à 1.13.
3. Doc 2 blocs 2.2 à 2.7 (largement couverts par le dépôt), puis 2.1, 2.8.
4. Relecture : chaque fait volatil daté, chaque affirmation du deck v16 recoupée, vérification des liens et des `alt`.

