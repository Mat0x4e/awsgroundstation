# Recherche pour les deux documents HTML AWS Ground Station

Date de relevé : 2026-12-16. Vérification automatisée des 43 liens (décembre 2026) : 38 ont répondu (2xx/3xx), 5 ont renvoyé une erreur 403 — vraisemblablement un blocage côté serveur plutôt qu'un lien mort (The Hacker News ×2, Dark Reading, Data Center Dynamics, NSA). Ces 5 liens n'ont pas été vérifiés dans un navigateur. Langue : français, termes techniques en anglais.

Convention (reprise de `PLAN.md` et de `SKILL.md`) :

- **[AWS]** fait public AWS, avec URL.
- **[tiers]** fait public hors AWS (éditeur, organisme de normalisation, presse), avec URL.
- **[retour d'expérience]** constaté en conditions réelles, sans détail de mise en oeuvre.
- **[notre architecture]** choix de conception de notre mise en oeuvre (non repris dans les documents publics sans ce tag).
- **[déduction]** raisonnement de l'auteur à partir de faits cités ; à ne pas présenter comme un fait AWS.
- **[non vérifié]** voir la section 15.

Licences : reformulations uniquement, aucune citation de plus de quelques mots. Aucun identifiant de compte, d'instance, de contact, de bucket ni adresse IP n'apparaît ici. La colonne « Accès » vaut 2026-12-16 partout.

Limite d'outil : la lecture des PDF (EUMETSAT, CCSDS) a échoué (le lecteur n'accepte que du texte/HTML). Pour ces documents, seuls les extraits de résultats de recherche ont été exploitables ; c'est signalé à chaque fois.

## 1. Réseau d'antennes et couverture par latitude

| # | Fait | Source | Accès |
|---|---|---|---|
| 1.1 | La liste officielle compte 11 sites : Alaska 1, Bahrain 1, Cape Town 1, Dubbo 1, Hawaii 1, Ireland 1, Ohio 1, Oregon 1, Punta Arenas 1, Singapore 1, Stockholm 1. Depuis le 16 juin 2026, AWS ne prend plus en charge les antennes de Séoul. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/aws-ground-station-antenna-locations.html | 2026-12-16 |
| 1.2 | Quatre sites sont « non physiquement situés dans une région AWS » : Alaska 1 (rattaché à us-west-2), Dubbo 1 (ap-southeast-2), Hawaii 1 (us-west-2), Punta Arenas 1 (sa-east-1). Rattachements des autres : Bahrain me-south-1, Cape Town af-south-1, Ireland eu-west-1, Ohio us-east-2, Oregon us-west-2, Singapore ap-southeast-1, Stockholm eu-north-1. [AWS] | même page | 2026-12-16 |
| 1.3 | Les données d'un site peuvent être livrées vers n'importe quelle région AWS supportée (la région de livraison se choisit à la configuration). [AWS] | même page | 2026-12-16 |
| 1.4 | Le billet AWS de 2025 sur Skynopy parlait de 12 sites physiques ; le 12e était Séoul, retiré en juin 2026. Cohérent avec la page ci-dessus. [AWS] | https://aws.amazon.com/blogs/publicsector/extending-operational-ground-networks-for-in-orbit-satellites/ | 2026-12-16 |
| 1.5 | Il existe des « Dedicated Antennas » : antennes construites sur mesure, gérées par AWS, pas limitées aux sites publics ni à leurs capacités, rattachables à toute région AWS existante, y compris sans Ground Station. Lieux et capacités non publiés. Contact via AWS Support. Ajouté à la documentation le 14 avril 2026. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/dedicated-antennas.html ; https://docs.aws.amazon.com/ground-station/latest/ug/doc-history.html | 2026-12-16 |
| 1.6 | Capacités communes à tous les sites : X-band wideband 7750-8500 MHz (10 chemins, 50-400 MHz, 5 RHCP + 5 LHCP, 400 MHz agrégés par polarisation, nécessite l'Agent, non disponible à Alaska 1 et Punta Arenas 1) ; S-band downlink 2200-2290 MHz (jusqu'à 40 MHz) ; X-band narrowband downlink 7750-8500 MHz (jusqu'à 40 MHz) ; S-band uplink 2025-2110 MHz (jusqu'à 40 MHz, EIRP 20-50 dBW) ; uplink echo ; X-band demod/decode jusqu'à 500 MHz ; suivi auto et programmé. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/locations.capabilities.html | 2026-12-16 |
| 1.7 | La FAQ donne des plages un peu différentes (S émission 2025-2120, S réception 2200-2300, X réception 7750-8400 MHz) et liste les orbites LEO, NGSO et MEO. La page « capabilities » est plus précise et plus récente : à retenir en cas d'écart. Wideband DigIF cité par la FAQ : Hawaii, Ohio, Oregon, Cape Town, Ireland, Stockholm, Singapore, Dubbo, Bahrain (donc ni Alaska ni Punta Arenas, cohérent avec 1.6). [AWS] | https://aws.amazon.com/ground-station/faqs/ | 2026-12-16 |
| 1.8 | Le jumeau numérique (« digital twin ») duplique chaque site avec le préfixe « Digital Twin » (mêmes capacités, masque de site, coordonnées GPS réelles). Disponible dans toutes les régions où Ground Station l'est. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/digital-twin.html | 2026-12-16 |

### Latitudes (aucune latitude n'est publiée dans les pages lues)

Les pages AWS lues ne donnent que des noms de lieu. Les valeurs ci-dessous sont des **approximations de l'auteur à partir du nom de la ville ou du pays** [déduction], pas des coordonnées d'antenne. Pour une valeur exacte, l'AWS indique que les coordonnées figurent dans les métadonnées des sites du jumeau numérique (source : digital-twin.html ci-dessus) ; nous ne les avons pas extraites.

| Site | Latitude approximative | Remarque |
|---|---|---|
| Stockholm 1 | ~59 N | Plus haut site documenté avec une position connue |
| Alaska 1 | non vérifié (localisation exacte non publiée dans les pages lues) | Probablement le site le plus au nord ; ne pas afficher de valeur |
| Ireland 1 | ~53 N | |
| Oregon 1 | ~45 N | |
| Ohio 1 | ~40 N | |
| Bahrain 1 | ~26 N | |
| Hawaii 1 | ~20 N | |
| Singapore 1 | ~1 N | |
| Dubbo 1 | ~32 S | |
| Cape Town 1 | ~34 S | |
| Punta Arenas 1 | ~53 S | Hémisphère sud le plus haut |

Lecture à proposer (formulation prudente) : les sites couvrent de ~53 S à ~59 N au minimum (Alaska non chiffré) ; aucun site AWS documenté près des pôles. Pour un satellite en orbite polaire héliosynchrone, les sites de haute latitude voient chaque orbite ; KSAT exploite des sites polaires (Svalbard, Troll) [tiers : voir `docs/UPLINK_AWS_VS_KSAT.md` et https://www.datacenterdynamics.com/en/news/microsoft-retires-ground-station-services-sells-antenna-to-sli/ qui cite Svalbard côté KSAT]. Le nombre d'antennes par site s'obtient par `ListAntennas` (API), pas par la documentation : non chiffré ici.

Retour d'expérience [retour d'expérience] : le masque effectif est ~10 deg (pas 5), le mur de 7 jours existe, et Cape Town, Hawaii, Ohio, Oregon et Stockholm sont mentionnées comme sites accessibles pour NOAA-20. Les 11 sites correspondent aux 11 sites tarifés de l'API de prix (`SKILL.md`).

## 2. Satellites publics (PBS) et procédure d'ajout

| # | Fait | Source | Accès |
|---|---|---|---|
| 2.1 | La page d'onboarding liste comme satellites à diffusion publique : Aqua, SNPP, JPSS-1/NOAA-20, Terra. Aucun uplink possible vers eux, seulement le chemin de descente public. Une fois onboardés, ils sont utilisables immédiatement avec des modèles CloudFormation préconfigurés. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/getting-started.step1.html | 2026-12-16 |
| 2.1b | Retour de l'équipe AWS Ground Station (décembre 2026) : l'uplink n'est activé que sur demande du client, qui paie la licence de spectre, et uniquement pour un satellite qu'il possède ou qu'il est autorisé à opérer ; impossible pour les satellites à diffusion publique (PBS). [AWS, retour équipe] | Échange avec l'équipe AWS Ground Station (non public) | 2026-12-16 |
| 2.2 | Écart de la documentation : un billet AWS indique qu'Aqua n'est plus supporté depuis le 30 novembre 2024 (qualité dégradée, fin de vie), alors que la page d'onboarding le liste encore. [AWS] | https://aws.amazon.com/blogs/publicsector/earth-observation-using-aws-ground-station/ | 2026-12-16 |
| 2.3 | S-NPP : NOAA a cessé la livraison des données le 2 novembre 2026 (diffusion directe HRD désactivée à la même date) et prévu la désorbitation en décembre 2026 ; la page NESDIS indique une désorbitation le 12 décembre 2026. La documentation AWS liste toujours SNPP. [tiers] | https://www.nesdis.noaa.gov/news/cessation-of-suomi-national-polar-orbiting-partnership-s-npp-data-users-onafter-november-2-2026 ; https://www.nesdis.noaa.gov/suomi-national-polar-orbiting-partnership-suomi-npp-satellite | 2026-12-16 |
| 2.4 | Donc, à la date du relevé, parmi les 4 satellites listés par AWS : Aqua (retiré par AWS), SNPP (arrêté), il reste Terra et NOAA-20. Le statut opérationnel de Terra n'a pas été vérifié (voir 15). | déduction des lignes 2.1 à 2.3 | 2026-12-16 |
| 2.5 | NOAA-21 (JPSS-2, NORAD 54234) n'est pas dans la liste AWS mais est accessible après onboarding spécifique. [retour d'expérience] | `docs/SATELLITES_PBS_AND_UPLINK.md` | 2026-12-16 |
| 2.6 | Procédure d'onboarding documentée par AWS : (1) vérifier que le satellite correspond à la géographie et aux fréquences des sites ; (2) soumettre le Satellite Onboarding Questionnaire dans la console (résumé de mission, organisation, fréquences, date de lancement, type d'orbite, usage du jumeau numérique) ; (3) après acceptation, AWS demande les licences réglementaires aux sites choisis ; (4) le satellite devient visible et AWS notifie. Des NDA sont requis. Processus manuel. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/getting-started.step1.html | 2026-12-16 |
| 2.7 | La FAQ confirme que le client fait ses propres déclarations UIT et FCC, puis AWS obtient les licences de station sol, avec estimation de coût par site avant accord. Délais indicatifs et non contractuels : Australie 9+ mois, Bahreïn 6+, Chili 3-6, Irlande 45 jours, Afrique du Sud 3-6, Suède 3+, Singapour 6+, États-Unis 3+. [AWS] | https://aws.amazon.com/ground-station/faqs/ | 2026-12-16 |
| 2.8 | Procédure pour **ajouter un nouveau satellite public à la liste PBS** : aucune page AWS lue ne la décrit. Seule la voie « demander à AWS » (questionnaire ou Support) est documentée pour l'onboarding ; qui décide d'ajouter un PBS n'est pas public. [non vérifié] Voir aussi le dépôt : `docs/SATELLITES_PBS_AND_UPLINK.md` (« la voie réaliste est de demander à AWS »). | — | 2026-12-16 |
| 2.9 | Un satellite dont les données sont publiques n'a pas forcément une diffusion directe publique ; il faut l'autorisation de l'opérateur pour qu'AWS licencie la descente. [retour d'expérience, cohérent avec 2.6] | `docs/SATELLITES_PBS_AND_UPLINK.md` | 2026-12-16 |

## 3. Logiciels fournis par AWS, recommandés, et standards

| # | Fait | Source | Accès |
|---|---|---|---|
| 3.1 | AWS fournit trois logiciels « communs » : l'AWS Ground Station Agent (reçoit les flux DigIF, de 40 à 400 MHz, livre vers n'importe quelle IP publique AWS, correction d'erreur FEC, chiffrement avec une clé KMS gérée par le client) ; l'application dataflow endpoint (réseau pour envoyer/recevoir entre les antennes et vos EC2, usage uplink et downlink) ; un SDR (modulation/démodulation). [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.ec2-configuration.html | 2026-12-16 |
| 3.2 | AMI préconfigurées : celles avec l'application dataflow endpoint et un SDR sont partagées en privé après l'onboarding (recherche « groundstation » dans les AMI privées) ; celles avec l'Agent sont publiques. [AWS] | même page | 2026-12-16 |
| 3.3 | L'Agent est livré en RPM ; deux livraisons possibles : vers un EC2 qui vous appartient, ou vers S3 (service managé) ; un contact livre soit vers EC2 soit vers S3, pas les deux. [AWS] | https://docs.aws.amazon.com/ground-station/latest/gs-agent-ug/overview.html | 2026-12-16 |
| 3.4 | L'application dataflow endpoint est l'« RT Logic Data Defender » (nom cité dans un ancien billet AWS) ; c'est le logiciel que l'équipe désigne par DDX ; l'API REST du dépôt s'appelle `dataDefender`. Le lien nom-produit est une **déduction** à partir de ces deux éléments. [AWS + pratique] | https://aws.amazon.com/blogs/publicsector/earth-observation-using-aws-ground-station/ ; `SKILL.md` | 2026-12-16 |
| 3.5 | Logiciels « métier » recommandés dans les exemples AWS : RT-STPS et IPOPP de NASA Direct Readout Labs (modèle demod/decode avec dataflow endpoint), pour obtenir du Level 0 puis des produits ; Polar2Grid pour le Level 3 ; un tutoriel MathWorks pour traiter les données S3 ; des SDR du Marketplace AWS (exemple : Amphinicy Blink avec le wideband DigIF). [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/examples.pbs-dataflow-endpoint-demod-decode.html ; https://docs.aws.amazon.com/ground-station/latest/ug/examples.pbs-to-s3.html ; https://aws.amazon.com/blogs/publicsector/building-high-throughput-satellite-data-downlink-architectures-aws-ground-station-wideband-digif-amphinicy-blink-sdr/ ; https://aws.amazon.com/blogs/publicsector/virtualizing-satellite-ground-segment-aws/ | 2026-12-16 |
| 3.6 | Les modems matériels peuvent être remplacés par des modems logiciels, y compris FPGA (EC2 F2), selon un billet AWS (titre et résumé lus seulement). [AWS, partiel] | https://aws.amazon.com/blogs/publicsector/agile-satellite-communication-ground-systems-with-amazon-ec2-f2-fpga-solutions/ | 2026-12-16 |

### Respect des standards (matrice)

| Interface | Standard / format | Respect | Source |
|---|---|---|---|
| DigIF narrowband (≤ 40 MHz) downlink | VITA 49 Signal Data/IP | Oui, standard VITA | https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.html |
| DigIF wideband (> 40 MHz) downlink | « AWS Ground Station Class 2 packets » ; détails fournis à l'onboarding | Format propre à AWS, non public dans les pages lues | même page |
| Uplink (antenna-uplink) et uplink echo | VITA 49 Signal Data/IP, obligatoire | Oui | même page |
| Demod/decode | « Demodulated/Decoded Data/IP Format » ; la page EC2 parle de VITA 49 Extension Data/IP | Extension du cadre VITA 49 ; observé en conditions réelles : paquets VITA 49 d'extension, trames de 1 024 octets [retour d'expérience] | https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.ec2-configuration.html ; `docs/SYNC_PIPELINE.md` |
| Charge utile NOAA-20 | CADU conformes CCSDS | Oui, côté satellite ; AWS livre le contenu en VITA 49 / pcap | https://github.com/aws-samples/aws-groundstation-s3-data-delivery |
| Éphémérides OEM | CCSDS OEM (format KVN) avec restrictions AWS | Oui, avec restrictions | https://docs.aws.amazon.com/sdk-for-sap-abap/v1/api/latest/gst/model/_AWS1_CL_GSTEPHEMERISDATA.html |
| Éphémérides TLE | TLE, dont codage Alpha-5 depuis le 28 mai 2026 (numéros 100 000 à 339 999) | Oui | https://docs.aws.amazon.com/ground-station/latest/ug/doc-history.html |
| Transport dataflow endpoint | DTLS, certificats auto-signés, sans configuration | Standard de transport ; DTLS 1.2 observé [retour d'expérience] | https://docs.aws.amazon.com/ground-station/latest/ug/security.encryption-during-transit.html |
| Transport Agent | KMS (clé client) + FEC | Mécanisme AWS, pas un standard spatial | même page |
| CCSDS SDLS (sécurité de la couche liaison de données) | Blue Book CCSDS 355.1-B-1 (procédures étendues, février 2020) | **Aucune mention de SDLS dans la documentation AWS lue** | https://public.ccsds.org/Pubs/355x1b1.pdf (existence seulement) |
| Protocoles de commande/télémétrie CCSDS (SLE, CLTU) | — | Pas de SLE fourni par AWS ; KSAT en propose (voir `docs/UPLINK_AWS_VS_KSAT.md`) | dépôt |

Point d'attention pour le texte : « conforme aux standards » doit se dire par interface (tableau ci-dessus), car AWS suit VITA 49 sur le narrowband et l'uplink, mais utilise un format propre sur le wideband.

## 4. Chiffrement de la charge utile par le client, sans déléguer les clés

| # | Fait | Source | Accès |
|---|---|---|---|
| 4.1 | La FAQ indique que le client garde le contrôle des clés qui servent à autoriser et chiffrer les données vers le satellite ; les données descendues vers S3 sont chiffrées côté serveur (SSE). L'accès à la passerelle antenne est limité aux dataflow endpoints déclarés. [AWS] | https://aws.amazon.com/ground-station/faqs/ | 2026-12-16 |
| 4.2 | Flux Agent : chiffrés avec une clé KMS gérée par le client, déclarée dans `streamsKmsKey` du mission profile ; les permissions du service sur cette clé passent par la politique de clé. L'Agent déchiffre sur votre EC2. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/security.encryption-during-transit.html | 2026-12-16 |
| 4.3 | Flux dataflow endpoint : DTLS avec certificats auto-signés. Pas de clé client. [AWS] | même page | 2026-12-16 |
| 4.4 | Au repos : chiffrement par défaut avec clés détenues par AWS ; une clé client symétrique est possible pour les éphémérides TLE/OEM et azimut-élévation (la politique de clé doit autoriser le service). Aucune clé client documentée pour les données de charge utile elles-mêmes dans cette page. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/security.encryption-at-rest.html | 2026-12-16 |
| 4.5 | Conséquence pour l'exigence « chiffrer sans déléguer au cloud » : (a) chiffrement de transport : le service doit pouvoir utiliser la clé KMS (Agent) ou termine DTLS (endpoint), donc la clé de transport n'est pas hors de portée du service ; (b) chiffrement de la charge utile au niveau liaison ou application (par exemple SDLS ou chiffrement applicatif appliqué par le satellite) : le service ne le connaît pas ; en DigIF il reçoit des échantillons, donc le contenu chiffré passe tel quel. Pour le mode demod/decode, la documentation ne dit pas si des trames protégées sont transmises intactes. [déduction ; (b) en demod/decode non vérifié] | croisement 4.1-4.4 et section 3 | 2026-12-16 |
| 4.6 | Dépôt : l'uplink passe par IQ ; le client module lui-même ; AWS n'émet aucune métrique côté uplink ; l'analyse SDLS est en annexe A de `docs/UPLINK_AWS_VS_KSAT.md`. [retour d'expérience/dépôt] | `docs/UPLINK_AWS_VS_KSAT.md` | 2026-12-16 |
| 4.7 | Le chiffrement de la charge métier sans déléguer au fournisseur est d'intérêt, mais n'est pas la priorité (exigence). | exigences | — |

## 5. Feuille de route publique, « Leo », vision

### Feuille de route

Aucune feuille de route publique datée n'a été trouvée sur les pages AWS lues (voir 15). L'historique de la documentation sert de substitut factuel :

| Date | Évolution | Source |
|---|---|---|
| 2019-05-23 | Version initiale du service | https://docs.aws.amazon.com/ground-station/latest/ug/doc-history.html |
| 2020-02 | Cross-region data delivery ; modèle AquaSnppJpss | même |
| 2023-04-12 | Agent et wideband DigIF | même |
| 2024-03-26 | Contacts planifiables jusqu'à 30 secondes hors fenêtre de visibilité | même |
| 2024-07-18 | L'Agent a son propre guide | même |
| 2024-08 | Digital twin disponible en GA (annonce) | https://aws.amazon.com/about-aws/whats-new/2024/08/digital-twin-available-aws-ground-station/ |
| 2025-09-11 | Cross-region sans configuration ni approbation spéciale | doc-history |
| 2025-10-22 | Éphémérides azimut-élévation | doc-history |
| 2025-12-10 | CancelContact étendu (arrêt d'un contact en cours, facturation précisée) | doc-history ; https://docs.aws.amazon.com/ground-station/latest/ug/contacts.billing.html |
| 2026-04-14 | UpdateContact et versionnage ; ListAntennas ; ListGroundStationReservations ; Dedicated Antennas | doc-history |
| 2026-05-28 | TLE Alpha-5 | doc-history |
| 2026-06-16 | Fin des antennes de Séoul | https://docs.aws.amazon.com/ground-station/latest/ug/aws-ground-station-antenna-locations.html |

La date d'une fonction n'est pas la date d'annonce : la colonne est celle de la documentation, sauf la ligne 2024-08.

### « Leo »

- Le terme « Leo » n'apparaît dans aucun fichier de `docs/` du dépôt (recherche faite). [retour d'expérience/dépôt]
- « Leo » désigne **Amazon Leo** (confirmé par le propriétaire le 2026-12-16), nom permanent donné par Amazon le 13 novembre 2025 à la constellation internet en orbite basse jusque-là appelée Project Kuiper ; le nom vient de « low Earth orbit ». Source : https://www.aboutamazon.com/news/amazon-leo/project-kuiper-becomes-amazon-leo (accès 2026-12-16). Confirmé par le régulateur américain (FCC) : le titulaire Kuiper Systems LLC l'appelle « Amazon Leo », Project Kuiper étant l'ancien nom : https://docs.fcc.gov/public/attachments/DA-26-553A1.txt (accès 2026-12-16).
- Autre lecture possible : « Leo » désigne simplement l'orbite basse (LEO) en général. Ce n'est pas tranchable avec les sources ; question au propriétaire.
- Lien technique Amazon Leo / AWS Ground Station : **aucune source trouvée** (pas d'annonce ni de documentation). Observations factuelles : Amazon Leo déclare construire ses propres stations passerelles (plus de 300 prévues, selon un article de presse citant des dépôts FCC ; antennes de 2,4 m en bandes 17,8-30 GHz) : https://www.datacenterdynamics.com/en/news/amazon-leo-files-for-three-new-6-antenna-ground-stations-in-florida-minnesota-and-texas/ (accès 2026-12-16). Ces bandes (Ka) sont hors des capacités S/X des sites publics AWS (voir 1.6). [tiers + déduction]
- Le volet usage interne/externe relève du propriétaire du document.

## 6. Stratégies d'hybridation et « cloud au pied des antennes »

| # | Fait | Source | Accès |
|---|---|---|---|
| 6.1 | Un billet de référence AWS (2022) décrit des scénarios pour opérateurs : A) AWS Ground Station en X-band downlink avec S3 ; B) S-band commande/contrôle avec SDR sur EC2 ; C) antenne tierce avec calcul dans le cloud via AWS Direct Connect ; D) antenne tierce en haut débit ; E) antenne tierce avec calcul sur **AWS Outposts** placé au plus près de l'antenne, puis Direct Connect vers le cloud ; F) antenne mobile ou intermittente avec la famille **AWS Snow** ; G) antenne et DSP tiers, cloud pour les phases pré/post-contact. Il précise que Outposts sert à loger des modems logiciels (SDR) près des antennes sans gérer le matériel sous-jacent. [AWS] | https://aws.amazon.com/blogs/publicsector/virtualizing-satellite-ground-segment-aws/ | 2026-12-16 |
| 6.2 | Le même billet dit qu'un opérateur existant peut garder ses antennes ou utiliser AWS pour compléter son empreinte. [AWS] | même page | 2026-12-16 |
| 6.3 | Programme « Ground Station as a Service (GSaaS) Partner Program » : un fournisseur de stations ajoute AWS Ground Station à son réseau pour offrir des sites supplémentaires et la livraison de données AWS, sans investissement initial ; les partenaires offrent aussi le « Satellite Operated as a Service » (LEOP, etc.) et une facturation flexible. [AWS] | https://aws.amazon.com/blogs/publicsector/aws-expands-ground-station-as-a-service-partner-program-with-ksat/ | 2026-12-16 |
| 6.4 | Modèle « stationless » avec un partenaire : EnduroSat (Balkan-1) a étendu sa capacité de descente via Skynopy et AWS, passant du sandbox (digital twin) à l'exploitation en moins de 45 jours ; Skynopy utilise le jumeau numérique pour un bac à sable, la capture d'IQ en « co-visibilité » et ACM/VCM. [AWS] | https://aws.amazon.com/blogs/publicsector/extending-operational-ground-networks-for-in-orbit-satellites/ | 2026-12-16 |
| 6.5 | Les Dedicated Antennas (voir 1.5) forment un autre palier : antenne dédiée gérée par AWS, rattachable à une région AWS quelconque. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/dedicated-antennas.html | 2026-12-16 |
| 6.6 | Ce que dit le billet de 2022 sur « cloud au pied des antennes » est un **modèle d'architecture** (Outposts près d'une antenne tierce), pas une offre produit Ground Station. Aucune page lue ne décrit une offre Ground Station « edge » ni Local Zones pour ce besoin (voir 15). [déduction] | — | 2026-12-16 |
| 6.7 | Une limite citée par AWS pour le cloud distant : transporter du signal numérisé de plusieurs centaines de MHz sur Direct Connect peut bloquer ; d'où le calcul près de l'antenne (scénarios E à G). [AWS] | même billet 6.1 | 2026-12-16 |

## 7. Partenariats

| # | Fait | Source | Accès |
|---|---|---|---|
| 7.1 | Le 29 juillet 2025, KSAT et AWS ont annoncé une collaboration élargie : KSAT intègre les capacités AWS Ground Station dans ses offres commerciales existantes, et propose l'accès à ses antennes et à celles d'AWS depuis ses offres. [tiers] | https://press.aboutamazon.com/aws/2025/7/kongsberg-satellite-services-ksat-announces-collaboration-with-amazon-web-services-to-transform-space-mission-solutions ; https://www.ksat.no/news/news-archive/20152/collaboration-of-ksat-and-aws-to-transform-space-mission-solutions2/ | 2026-12-16 |
| 7.2 | Billet AWS associé (partenariat GSaaS) : KSAT = plus de 40 sites et plus de 200 antennes multi-missions, centre d'exploitation 24/7 à Tromsø (TNOC). Le dépôt cite 300+ antennes et ~28 sites d'après une page KSAT : **écart non résolu**, à citer avec la source et la date. [AWS] | https://aws.amazon.com/blogs/publicsector/aws-expands-ground-station-as-a-service-partner-program-with-ksat/ ; `docs/UPLINK_AWS_VS_KSAT.md` | 2026-12-16 |
| 7.3 | Janvier 2026 : Skynopy (société de Paris, fondée en 2023) rejoint le programme GSaaS. [AWS] | même billet 7.2 | 2026-12-16 |
| 7.4 | Le billet précise que l'annonce porte sur les clients commerciaux et ne change rien pour les clients gouvernementaux, de sécurité nationale et de défense. [AWS] | même billet 7.2 | 2026-12-16 |
| 7.5 | Autres partenaires GSaaS : la liste complète n'est pas publique dans les pages lues (« contactez votre équipe compte »). [non vérifié] | — | 2026-12-16 |

### Clients et intégrations référencés publiquement

| Client | Contexte | Source |
|---|---|---|
| Capella Space (SAR), Satellogic (imagerie) | Citations de dirigeants dans un billet AWS de 2022 ; ne pas les présenter comme actuelles sans revérification | https://aws.amazon.com/blogs/publicsector/virtualizing-satellite-ground-segment-aws/ |
| EnduroSat (Balkan-1) via Skynopy | Étude de cas 2025 | https://aws.amazon.com/blogs/publicsector/extending-operational-ground-networks-for-in-orbit-satellites/ |
| University of Sydney (CUAVA-2, Waratah Seed) | Étude de cas AWS | https://aws.amazon.com/solutions/case-studies/university-of-sydney-aws-case-study/ (titre et résumé lus) |
| HawkEye 360 | Cité dans le deck v16 ; **non retrouvé** dans les sources lues | — |

## 8. Concurrents

| # | Fait | Source | Accès |
|---|---|---|---|
| 8.1 | Microsoft a annoncé en octobre 2024 le retrait d'Azure Orbital Ground Station ; les clients existants avec un satellite privé licencié pouvaient l'utiliser jusqu'au 18 décembre 2024. [tiers] | https://learn.microsoft.com/en-us/azure/orbital/license-spacecraft ; https://www.datacenterdynamics.com/en/news/microsoft-retires-ground-station-services-sells-antenna-to-sli/ | 2026-12-16 |
| 8.2 | Dix antennes de 6 m en S et X ont été vendues à Space Leasing International (SLI), louées à RBC Signals ; RBC propose son offre GSaaS via l'Azure Marketplace. [tiers] | même article DCD | 2026-12-16 |
| 8.3 | KSAT est à la fois partenaire (7.1) et concurrent direct (réseau d'antennes propre, SLE, modem côté KSAT). Voir `docs/UPLINK_AWS_VS_KSAT.md`. [dépôt] | dépôt | 2026-12-16 |
| 8.4 | RBC Signals : plus de 50 sites propres et partenaires, bandes VHF à optique. [tiers] | même article DCD | 2026-12-16 |
| 8.5 | Leaf Space, ATLAS Space Operations, SSC, Viasat, etc. : non recherchés individuellement dans cette passe. [non vérifié] | — | — |

## 9. Offre, tarif, SLA

| # | Fait | Source | Accès |
|---|---|---|---|
| 9.1 | Facturation à la minute, durée arrondie à la minute supérieure ; le tarif dépend (a) de la largeur de bande instantanée : narrowband ≤ 40 MHz, wideband > 40 MHz ; (b) du site. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/contacts.billing.html | 2026-12-16 |
| 9.2 | Deux modes : On-Demand (sans engagement, réservable de 15 minutes à 7 jours à l'avance) et Reserved (tarif réduit, meilleure planification, engagement mensuel, prix réservé sur demande au représentant AWS). L'annulation à plus de 15 minutes du début est possible ; frais d'annulation à hauteur du prix du contact en On-Demand selon la FAQ. [AWS] | https://aws.amazon.com/ground-station/faqs/ ; contacts.billing.html | 2026-12-16 |
| 9.3 | Arrêter un contact en cours : facturé sur la durée prévue sauf contacts « doublons » replanifiés ensuite sur le même site et le même compte (scénarios 1 à 8 de la page). [AWS] | contacts.billing.html | 2026-12-16 |
| 9.4 | Tarifs par site : la page de prix web n'affiche pas de chiffres ; l'API Price List les donne. Au 2026-09-01 : 10 USD narrowband / 22 USD wideband à Bahrain, Cape Town, Ireland, Ohio, Oregon, Singapore, Stockholm ; 15 / 25 à Alaska, Dubbo, Hawaii, Punta Arenas. [AWS, API Price List] | `.kiro/skills/aws-ground-station/SKILL.md` | 2026-12-16 |
| 9.5 | Exemple facturé : passage d'environ 11 min facturé 12 min, soit 120 USD au tarif bande étroite de Stockholm (exemple, à titre indicatif). Contacts terminés en échec côté configuration client non facturés (mais AWS ne l'écrit pas : ne pas en faire une règle). [retour d'expérience] | `SKILL.md` | 2026-12-16 |
| 9.6 | Argument AWS : économie « jusqu'à 80 % » sur les opérations sol, sans engagement long terme. C'est un argument marketing. [AWS] | https://aws.amazon.com/ground-station/ | 2026-12-16 |
| 9.7 | **SLA** : il existe un SLA publié (dernière mise à jour 2 mai 2022). Engagement : 99,9 % de disponibilité mensuelle par région AWS. Crédits : 10 % si 99,0 % ≤ taux < 99,9 % ; 25 % si 95,0 % ≤ taux < 99,0 % ; 100 % si < 95,0 %. [AWS] | https://aws.amazon.com/ground-station/sla/ | 2026-12-16 |
| 9.8 | Ce que mesure ce SLA : la disponibilité est calculée par intervalles de 5 minutes comme la part de requêtes `ReserveContact`, `ListContact` ou `CancelContact` qui ne renvoient pas d'erreur 500 ou 503. Il ne mesure ni la réussite d'un contact ni la qualité de la liaison. Exclusions : cas de force majeure, mauvaise configuration client, clés KMS désactivées, etc. Crédit uniquement sur demande via Support. [AWS ; la dernière phrase sur la portée est une lecture de l'auteur] | même page | 2026-12-16 |
| 9.9 | Prix de licence spectre par site : sur devis après le questionnaire d'onboarding. [AWS] | FAQ | 2026-12-16 |

## 10. Flux, vision SI, services AWS connexes

| # | Fait | Source | Accès |
|---|---|---|---|
| 10.1 | Pour chaque chemin de communication on choisit synchrone ou asynchrone. Synchrone : quasi temps réel, uplink possible, downlink narrowband et wideband. Asynchrone : downlink seulement ; livraison vers S3 en fichiers pcap, déposés toutes les 30 secondes pendant la réception ; pas d'uplink depuis S3. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/getting-started.step2.html | 2026-12-16 |
| 10.2 | Synchrone : EC2 avec soit l'Agent, soit l'application dataflow endpoint ; configuration via « Dataflow Endpoint Groups » ; la FAQ précise qu'avant le contact l'EC2 établit la connexion avec la passerelle d'antenne via une interface réseau (ENI). [AWS] | getting-started.step2.html ; FAQ | 2026-12-16 |
| 10.3 | Le jumeau numérique émet les mêmes événements EventBridge et réponses d'API que la production, mais ne gère pas la livraison de données (dataflows) ni la télémétrie. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/digital-twin.html | 2026-12-16 |
| 10.4 | Services connexes cités par AWS : EC2, S3, VPC, KMS (clés), CloudFormation (recommandé), EventBridge (événements de contact), Lambda et Step Functions (logique événementielle), ECS/EKS/Fargate (conteneurs), DynamoDB, Timestream, SageMaker, Athena, Glue, QuickSight, CloudFront, DataSync, Direct Connect, Outposts, Snow Family, Marketplace. [AWS] | https://aws.amazon.com/blogs/publicsector/virtualizing-satellite-ground-segment-aws/ ; https://docs.aws.amazon.com/ground-station/latest/gs-agent-ug/overview.html | 2026-12-16 |
| 10.5 | Échanges avec un tiers (pour la vision SI) : (1) l'opérateur du satellite doit autoriser l'usage (NDA, questionnaire) pour un satellite non PBS ; (2) AWS dépose les licences auprès des régulateurs locaux ; (3) les clients peuvent autoriser d'autres comptes AWS à planifier des contacts pour leur satellite (FAQ) ; (4) un partenaire GSaaS peut s'interposer ; (5) pour un satellite PBS, l'éphéméride est gérée par AWS (source Space-Track). [AWS + retour d'expérience] | FAQ ; `SKILL.md` | 2026-12-16 |
| 10.6 | Contacts livrés vers un compte donné ; événements PREPASS/PASS/POSTPASS via EventBridge ; métriques CloudWatch émises dans la région du site du contact (précision du 2025-12-02). [AWS] | doc-history | 2026-12-16 |

## 11. Éphémérides et temps

| # | Fait | Source | Accès |
|---|---|---|---|
| 11.1 | Formats acceptés pour le suivi : TLE, OEM (CCSDS, KVN) et azimut-élévation. Chiffrement possible avec une clé client. `UpdateContact` permet de fournir une éphéméride de remplacement (TLE, OEM ou azimut-élévation) jusqu'à 15 minutes avant le début du contact. [AWS] | https://docs.aws.amazon.com/ground-station/latest/ug/security.encryption-at-rest.html ; https://docs.aws.amazon.com/ground-station/latest/ug/contacts.html ; doc-history | 2026-12-16 |
| 11.2 | Satellite public : éphéméride gérée par AWS (source Space-Track). [retour d'expérience] | `SKILL.md`, `docs/SATELLITES_PBS_AND_UPLINK.md` | 2026-12-16 |
| 11.3 | Règles de fraîcheur des éphémérides et règles d'acceptation détaillées : pages AWS spécifiques (« Provide TLE ephemeris data », etc.) non lues. [non vérifié] | — | — |
| 11.4 | Gestion du temps : sur le récepteur, Amazon Time Sync + chrony ; le moniteur DDX peut afficher `chronySynchronized = false` à tort, il faut se fier à `chronyc`. [retour d'expérience] | `SKILL.md` | 2026-12-16 |
| 11.5 | Doppler : AWS ne documente pas de précompensation Doppler en uplink (config uplink = fréquence centrale fixe, polarisation, EIRP). [retour d'expérience/dépôt, marqué `[ask AWS]` dans la source] | `docs/UPLINK_AWS_VS_KSAT.md` | 2026-12-16 |

## 12. Uplink, Citizen-Band et satellites publics

- Uplink AWS : S-band 2025-2110 MHz seulement, jusqu'à 40 MHz, EIRP 20-50 dBW, avec uplink echo. [AWS] https://docs.aws.amazon.com/ground-station/latest/ug/locations.capabilities.html
- Pas d'uplink vers les satellites à diffusion publique : confirmé par la page d'onboarding (2.1).
- **Citizen-Band (CB)** (précisé par le propriétaire : radio CB). Régime français : 40 canaux autour de 27 MHz, 4 W maximum en AM, FM et BLU, usage libre. Sources : https://www.assemblee-nationale.fr/dyn/11/questions/QANR5L11QE13788 (accès 2026-12-16) ; https://www.assemblee-nationale.fr/dyn/12/questions/QANR5L12QE116223. Aucun satellite n'écoute ces fréquences (déduction + `docs/SATELLITES_PBS_AND_UPLINK.md`, partie 2) ; un texte plus récent peut avoir modifié les limites (à revérifier auprès de l'ANFR, https://www.anfr.fr/).
- **Analogue réaliste : le service d'amateur par satellite.** L'IARU coordonne les fréquences ; la personne responsable des communications doit être un radioamateur licencié (sauf autorisation écrite d'une administration) : https://www.iaru.org/wp-content/uploads/2019/12/short_info_paper.pdf (accès 2026-12-16). Bandes d'émission montantes en Europe : surtout VHF 144-146 MHz et UHF 435-438 MHz ; liste exacte non relevée ici [non vérifié] (voir https://www.iaru.org/reference/satellites/). Licence en France : certificat d'opérateur et indicatif via l'ANFR [non vérifié].
- **Compatibilité AWS** : l'émission AWS se limite à la bande S 2025-2110 MHz [AWS, capacités] ; 27 MHz (CB) et VHF/UHF amateur sont hors de ces bandes, donc AWS ne peut pas servir de relais d'uplink CB ou radioamateur [déduction].- Uplink réellement accessible au public (hors AWS) : satellites radioamateurs, balises 406 MHz Galileo SAR, Argos/Kineis sous contrat : détail dans `docs/SATELLITES_PBS_AND_UPLINK.md` et `docs/UPLINK_AWS_VS_KSAT.md`. L'AWS ne peut pas émettre en dehors du S-band 2025-2110 MHz [AWS, capacités].

## 13. Satellite météo européen (downlink seul) : Meteosat / MTG / Metop

| # | Fait | Source | Accès |
|---|---|---|---|
| 13.1 | Les Meteosat sont géostationnaires, positionnés à 0° de longitude (et un au-dessus de l'océan Indien). [tiers] | https://www-cdn.eumetsat.int/files/2023-09/HRDCPFactsheet_2023_en_FINAL.pdf (extrait de recherche ; PDF non lu) | 2026-12-16 |
| 13.2 | MTG-I1 a été lancé le 13 décembre 2022 sur Ariane 5 vers une orbite de transfert géostationnaire. Les publications EUMETSAT désignent les produits de Meteosat-12 (MTG-I1) ; l'identité MTG-I1 = Meteosat-12 est une **déduction** à partir de ces documents. [tiers] | https://www.issfd.org/ISSFD_2024/ISSFD2024_7-4.pdf (extrait) ; https://forums.eumetsat.int/wpcms/wp-content/uploads/2025/10/MTGUP-UG-27_EUM-Presentation.pdf (extrait) ; https://space.oscar.wmo.int/satellites/view/meteosat_12 | 2026-12-16 |
| 13.3 | Les données Meteosat/MTG sont distribuées aux utilisateurs par EUMETCast (multicast par satellite ou par réseau terrestre) ; plus de 4 000 stations de réception installées pour le système actuel (flyer 2023). La bande exacte de EUMETCast Europe n'a pas été confirmée par les sources lues. [tiers] | https://www-cdn.eumetsat.int/files/2023-09/EUMETCastFlyer_2023_en_FINAL.pdf ; https://www-cdn.eumetsat.int/files/2025-09/EUMETCast%20Flyer%202025.pdf (extraits) ; https://space.oscar.wmo.int/satellites/view/meteosat_12 | 2026-12-16 |
| 13.4 | AWS indique supporter les orbites LEO, NGSO et MEO (FAQ) ; un billet dit LEO et MEO. L'orbite géostationnaire n'est **pas** listée. [AWS] | https://aws.amazon.com/ground-station/faqs/ ; https://aws.amazon.com/blogs/publicsector/earth-observation-using-aws-ground-station/ | 2026-12-16 |
| 13.5 | Géométrie [déduction, calcul de l'auteur, Terre sphérique, coordonnées approximatives] : un satellite à 0° de longitude serait vu à environ 29 deg d'élévation depuis l'Irlande, 21 deg depuis Stockholm, 27 deg depuis Bahreïn, 46 deg depuis Le Cap ; sous l'horizon depuis l'Ohio. Cela montre que la visibilité n'est pas le blocage ; le blocage est que la diffusion publique de Meteosat/MTG n'est pas un signal que l'on capte par un chemin AWS documenté (13.3-13.4). | calcul local (non sourcé) | 2026-12-16 |
| 13.6 | Metop (orbite polaire héliosynchrone, ~830 km) : la diffusion directe AHRPT est en **bande L à 1701,3 MHz** (6 MHz de bande, QPSK, 3,5 Mbit/s) ; ses sites de référence indiquent 1701,3 et 1707 MHz. [tiers] | https://space.oscar.wmo.int/satellites/view/metop-c ; https://sigidwiki.com/wiki/METOP_Advanced_High_Resolution_Picture_Transmission_(AHRPT) | 2026-12-16 |
| 13.7 | La bande L (~1,7 GHz) est hors des plages de réception des sites AWS (S 2200-2290, X 7750-8500 MHz). Donc Metop AHRPT n'est pas recevable sur les antennes publiques AWS ; seule une Dedicated Antenna « construite à la demande » pourrait l'envisager (capacités non publiées). [AWS + tiers + déduction] | locations.capabilities.html ; sources 13.6 ; `docs/SATELLITES_PBS_AND_UPLINK.md` | 2026-12-16 |
| 13.8 | OSCAR cite aussi un lien X-band 7800 MHz (63 MHz, 70 Mbit/s) pour Metop « données brutes aux stations » : il sert l'exploitation EUMETSAT (station de Svalbard), pas une diffusion publique. Pas d'information sur un accès tiers via AWS. [tiers ; accès non vérifié] | https://space.oscar.wmo.int/satellites/view/metop-c ; https://www.esa.int/cs/articles/about-us/directorates/earth-observation-programmes/meteorological-missions/metop/operations | 2026-12-16 |
| 13.9 | Metop-SG : la diffusion directe a un ICD EUMETSAT ; sa bande n'a pas été extraite (PDF). [non vérifié] | https://user.eumetsat.int/s3/eup-strapi-media/EPS_SG_Metop_SG_Direct_Data_Broadcast_DDB_Radio_Frequency_RF_Space_to_Ground_Interface_Control_Document_ICD_f3c95dcdef.pdf | 2026-12-16 |

Conclusion factuelle à reprendre : Meteosat/MTG est géostationnaire (non listé dans les orbites supportées par AWS) et sa distribution passe par EUMETCast ; Metop AHRPT est en bande L, hors capacités S/X des antennes publiques. Aucun satellite météo européen n'est dans la liste PBS d'AWS. Le seul cas « faisable sur le papier » serait un satellite en X-band avec diffusion publique et accord de l'opérateur (procédure 2.6), non identifié ici.

## 14. CVE et attaques (récents, sourcés)

| # | Fait | Source | Accès |
|---|---|---|---|
| 14.1 | Août 2026 : chaîne de failles dans AIT-GUI (console web de l'AMMOS Instrument Toolkit de NASA/JPL, pour commander engins et instruments). Écoute sur toutes les interfaces (0.0.0.0:8080 par défaut), pas d'authentification par identifiants, pas de protection CSRF, traversée de chemin. Score 9,4 (CVSS 3.1) pour l'avis GHSA-p9r8-2q67-fp86 (sans CVE) ; un CVE distinct (CVE-2026-60112, 9,3 CVSS v4) traite le même défaut d'authentification ; la version 2.5.2 limite l'écoute au poste et bloque le cross-origin mais n'ajoute pas d'authentification, selon The Hacker News qui a relu le code. Aucune exploitation rapportée. [tiers] | https://thehackernews.com/2026/08/nasa-ait-gui-flaws-could-let.html | 2026-12-16 |
| 14.2 | 2025 : série de CVE dans NASA CryptoLib (implémentation logicielle de CCSDS SDLS-EP pour cFS et stations sol) : débordements de tampon et injection de commande, déclenchables par trames TC ou AOS malformées (DoS, voire exécution de code) ; exemples : CVE-2025-29909, CVE-2025-29911, CVE-2025-29912, CVE-2025-29913, CVE-2025-54878, CVE-2025-59534 (injection de commande, corrigé en 1.4), CVE-2025-64096 (débordement de pile, corrigé en 1.4). [tiers] | https://www.sentinelone.com/vulnerability-database/cve-2025-29909/ ; https://web.nvd.nist.gov/view/vuln/detail?vulnId=CVE-2025-59534 ; https://web.nvd.nist.gov/view/vuln/detail?vulnId=CVE-2025-29911 ; https://euvd.enisa.europa.eu/vulnerability/EUVD-2025-6608 ; https://opencve.alliance.unm.edu/cve/CVE-2025-64096 (descriptions lues dans les extraits de recherche ; page de la première URL non chargée, erreur 429) | 2026-12-16 |
| 14.3 | Pertinence : CryptoLib est la bibliothèque typique si l'on met en œuvre SDLS côté client (voir 4.5). Elle se trouve côté satellite et station du client, pas dans le service AWS. [déduction] | — | 2026-12-16 |
| 14.4 | KA-SAT (Viasat), 24 février 2022 : effacement de dizaines de milliers de modems par le logiciel AcidRain, après accès via un VPN mal configuré ; 5 800 éoliennes allemandes ont perdu la supervision ; attribution à la Russie par l'UE et le Royaume-Uni. [tiers] | https://www.darkreading.com/cyber-risk/satellites-ground-level-cybersecurity-problem ; https://thehackernews.com/2022/05/eu-blames-russia-for-cyberattack-on-ka.html | 2026-12-16 |
| 14.5 | 2026 : rapport Recorded Future relayé par Dark Reading : les attaques passent par le segment sol, le fournisseur, le terminal, le plan de gestion ; deux autres cas maritimes (2025, ~30 h d'indisponibilité). Une étude UCSD/Maryland a trouvé qu'environ la moitié des satellites géostationnaires observables émettaient des données non chiffrées. [tiers] | https://www.darkreading.com/cyber-risk/satellites-ground-level-cybersecurity-problem | 2026-12-16 |
| 14.6 | 24 mars 2026 : NSA, ASD/ACSC (Australie) et partenaires publient « Securing space: Cyber security for low earth orbit satellite communications ». Le segment sol y est décrit comme le plus interconnecté et vulnérable ; menaces : brouillage, usurpation, interception, malware, DoS, attaques sur l'identité. [tiers] | https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4443075/nsa-and-asds-acsc-release-joint-guidance-on-leo-satcom-system-risks-and-mitigat/ ; https://breakingdefense.com/2026/03/new-joint-intel-report-warns-of-cyber-threats-to-growing-leo-satellite-constellations/ | 2026-12-16 |
| 14.7 | Aucun bulletin de sécurité AWS spécifique à Ground Station (CVE ou avis) n'a été trouvé dans cette passe. [non vérifié] | — | 2026-12-16 |

Mise en garde : certaines pages presse reprennent des résumés de sites d'agrégation ; les faits importants (14.1, 14.4, 14.6) ont été recoupés avec au moins deux sources.

## Recoupement avec les faits vérifiés du dépôt (`.kiro/skills/aws-ground-station/SKILL.md`)

| Point (retour d'expérience) | Recoupement web | Verdict |
|---|---|---|
| Tarif par site (10/22 USD ; 15/25 à Alaska, Dubbo, Hawaii, Punta Arenas) | La doc confirme que le tarif dépend du site et de la bande étroite/large ; les chiffres ne sont pas sur la page de prix web | Cohérent ; chiffres appuyés par l'API de prix [retour d'expérience] |
| Facturation à la minute supérieure | Confirmé par la page de facturation AWS | Cohérent |
| Narrowband ≤ 40 MHz (NOAA-20 à 30 MHz) | Seuil de 40 MHz confirmé | Cohérent |
| Mur de 7 jours | La FAQ dit On-Demand de 15 min à 7 jours | Cohérent |
| Masque ~10 deg | Pas de valeur publique trouvée | [retour d'expérience] seulement |
| DTLS pour le dataflow endpoint, DDX obligatoire | Page de chiffrement en transit AWS : DTLS, certificats auto-signés ; page EC2 : application dataflow endpoint et AMI privées | Cohérent |
| 5 antennes onboardées pour NOAA-20 | Non vérifiable depuis le web | [retour d'expérience] |
| 4 PBS listés par AWS | Confirmé ; mais Aqua est retiré (2.2) et SNPP s'est arrêté (2.3) | À mettre à jour dans les documents |
| `SKILL.md` : « le deck v15 supposait du wideband : faux » | Définition AWS du narrowband confirmée | Cohérent |

## 15. Ce qui n'a pas pu être vérifié (et ce qui a été tenté)

**Vérification des liens (décembre 2026) :** 43 liens uniques vérifiés automatiquement : 38 ont répondu (2xx/3xx), 5 ont renvoyé une erreur 403 (The Hacker News ×2, Dark Reading, Data Center Dynamics, NSA). Ces 403 ressemblent à un blocage côté serveur plutôt qu'à un lien mort ; ils n'ont pas été vérifiés dans un navigateur. Les pages listées ci-dessous ont été atteintes lors de la collecte ; pour les 5 en 403, la date d'accès est celle du relevé initial.

Les 5 URL ayant renvoyé HTTP 403 :
- https://thehackernews.com/2026/08/nasa-ait-gui-flaws-could-let.html (The Hacker News, AIT-GUI)
- https://thehackernews.com/2022/05/eu-blames-russia-for-cyberattack-on-ka.html (The Hacker News, KA-SAT)
- https://www.darkreading.com/cyber-risk/satellites-ground-level-cybersecurity-problem (Dark Reading)
- https://www.datacenterdynamics.com/en/news/microsoft-retires-ground-station-services-sells-antenna-to-sli/ (Data Center Dynamics)
- https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4443075/nsa-and-asds-acsc-release-joint-guidance-on-leo-satcom-system-risks-and-mitigat/ (NSA)

1. **Latitudes exactes des 11 sites et nombre d'antennes par site.** Tenté : pages AWS « Locations » et « capabilities ». Aucune coordonnée publiée ; non interrogé `ListGroundStations`/`ListAntennas` (nécessite un compte). Les latitudes de la section 1 sont des approximations d'après le nom de lieu. Localisation exacte d'Alaska 1 inconnue.
2. **Feuille de route publique officielle.** Tenté : recherche « what's new », FAQ, page produit, historique de documentation. Pas de feuille de route datée publiée ; seul l'historique de documentation existe. Les jalons futurs ne sont donc pas documentés ici.
3. **« Leo » et la vision du service.** « Leo » désigne Amazon Leo (confirmé par le propriétaire le 2026-12-16 ; nom et date de rebranding sourcés). Aucun lien Amazon Leo / AWS Ground Station trouvé. Tenté : recherche croisée « Amazon Leo » et « AWS Ground Station ». L'usage interne/externe relève du propriétaire du document.
4. **Procédure d'ajout d'un nouveau satellite à la liste PBS d'AWS.** Seule la procédure d'onboarding générale est documentée (2.6). Tenté : pages « Onboard satellite », FAQ, exemples. Rien sur la décision d'ajout.
5. **Statut de Terra** (fin de mission éventuelle) : non cherché. Aqua et SNPP sont couverts (2.2, 2.3).
6. **Support du mode demod/decode pour des trames chiffrées par SDLS ou autre chiffrement liaison.** Aucune page AWS ne l'indique. Tenté : recherche « SDLS AWS Ground Station ». Seule la documentation CCSDS générique a été trouvée. Le point 4.5(b) en demod/decode reste une inférence.
7. **« Local Zones » et offre « edge » dédiée à Ground Station.** Tenté : recherches Outposts/Local Zones avec « ground station » ; seul le billet de 2022 mentionne Outposts (scénario E). Aucune page produit Ground Station sur Local Zones ou sur une offre de calcul au pied de l'antenne. Les statuts actuels d'Outposts racks de 2e génération n'ont pas été reliés à ce cas d'usage.
8. **Liste complète des partenaires GSaaS** et **clients actuels** (HawkEye 360, Capella aujourd'hui) : non vérifiés. Seuls KSAT, Skynopy, EnduroSat, University of Sydney, Capella et Satellogic (billet de 2022) sont sourcés. L'écart sur la taille du réseau KSAT (40+ sites/200+ antennes selon AWS, 28 sites/300+ antennes selon une autre source KSAT) n'est pas résolu.
9. **Autres concurrents** (Leaf Space, ATLAS, SSC, Viasat, etc.) : non recherchés.
10. **PDF EUMETSAT et CCSDS** : le lecteur n'a pas pu ouvrir les PDF ; seuls des extraits de recherche ont été vus. En particulier : bande de EUMETCast Europe, bande de la diffusion directe de Metop-SG, texte intégral de SDLS. Le fait que MTG-I1 soit Meteosat-12 est une déduction.
11. **Règles de fraîcheur et de validation des éphémérides** (pages « Provide TLE ephemeris data » etc.) : non lues.
12. **Bulletins de sécurité AWS pour Ground Station et CVE visant le dataflow endpoint / l'Agent** : aucun trouvé ; absence de résultat n'est pas une preuve d'absence.
13. **CVE CryptoLib** : les pages NVD/ENISA/Sentinel n'ont été lues que via leurs extraits de recherche (la lecture directe d'une page a échoué avec une erreur 429) ; les numéros et la nature des failles sont cohérents entre plusieurs extraits, mais les versions corrigées ne sont données que pour deux CVE.
14. **Citizen-Band** : traité en section 12 ; bandes et licences amateur à confirmer (IARU, ANFR).
15. **Doppler en uplink** et **règles de précompensation** : non documentés par AWS d'après les pages lues ; à demander à AWS.

## Sources principales (index)

AWS : `docs.aws.amazon.com/ground-station/latest/ug/` (locations, capabilities, onboarding, dataflows, EC2 configuration, security encryption pages, contacts billing, digital twin, dedicated antennas, doc history), guide de l'Agent (`/gs-agent-ug/overview.html`), FAQ et SLA (`aws.amazon.com/ground-station/`), blogs Public Sector (KSAT/Skynopy, EnduroSat, virtualisation du segment sol, observation de la Terre).
Hors AWS : communiqués Amazon et KSAT (juillet 2025), annonce Amazon Leo (13 novembre 2025), NOAA NESDIS (S-NPP), EUMETSAT et WMO OSCAR (Meteosat, Metop), CCSDS (SDLS), DCD et Microsoft Learn (Azure Orbital), The Hacker News, Dark Reading, NSA (sécurité LEO SATCOM).

Contenu reformulé pour respecter les licences des sources.
