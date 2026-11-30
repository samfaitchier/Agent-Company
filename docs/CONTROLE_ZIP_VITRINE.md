# Examiner la vitrine avant livraison

1. Dans le portail opérateur, ouvrez **Commande existante**, laissez **Version connue (facultatif)** vide et choisissez **Charger**. Une fois la vitrine préparée, relevez la version du dossier et l’empreinte du manifeste dans **Contrôle final de la vitrine**, puis choisissez **Télécharger la vitrine à contrôler**.
2. Extrayez `vitrine-a-controler.zip` dans un nouveau dossier local. Ouvrez la page d’entrée du brief dans le navigateur, généralement `accueil.html`, puis suivez les liens du menu. Conservez le dossier `assets/` à côté des pages HTML pour afficher les styles et les images.
3. Comparez chaque page aux contenus validés. Vérifiez les titres, les faits, les liens, les images et la lisibilité à largeur mobile. Au clavier, utilisez Tab et Maj+Tab pour parcourir les liens et contrôles et vérifiez que le focus reste visible.
4. Si le paquet contient des images, comparez les médias des pages avec les droits déclarés dans le panneau. Vérifiez la source et l’autorisation d’usage auprès du titulaire ou dans la pièce correspondante.
5. Si un formulaire de contact est présent, vérifiez sa présentation, les libellés et le parcours clavier. Pour vérifier la réception, utilisez un message fictif et un serveur de test configuré pour traiter `POST /contact` pour ce site. Le composant local enregistre le message dans la boîte du site sans envoyer d’e-mail.
6. Rechargez la commande comme à l’étape 1 et comparez la version du dossier et l’empreinte du manifeste à celles relevées. Si elles ont changé, téléchargez et examinez la version courante. Si un défaut subsiste, refusez la vitrine. Après examen favorable, confirmez l’avis visuel et acceptez, puis déclenchez la livraison locale.

Le portail affiche l’empreinte du manifeste du site. Pour comparer les deux archives après livraison, calculez le SHA-256 de chaque fichier ZIP avec `Get-FileHash` sous PowerShell. Les deux fichiers issus d’un même paquet doivent avoir la même empreinte.
