# Logo et icône
SVG du logo (`logo.svg`, `logo-mark.svg`…), chargés par `ui/theme/illustrations.pixmap(nom, largeur, folder=BRANDING)`.
Écrire `currentColor` pour les traits qui doivent suivre le thème.
`logo-mark.svg` est tricolore : `currentColor` (texte), `var(--text2)`, `var(--accent)` ; le charger par `illustrations.logo(largeur, jetons)`.
