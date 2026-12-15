# Logo et icône
SVG du logo (`logo.svg`, `logo-mark.svg`…), chargés par `ui/theme/illustrations.pixmap(nom, largeur, folder=BRANDING)`.
Écrire `currentColor` pour les traits qui doivent suivre le thème.
`logo-mark.svg` porte son propre dégradé de marque (#FF8A3D → #FF4F8B → #A259FF → #4F7BFF), identique dans tous les thèmes ; le charger par `illustrations.logo(largeur, jetons)`.
