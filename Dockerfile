# Utilise une image Debian avec Python 3.11
FROM python:3.11-bookworm

# Évite les prompts interactifs
ENV DEBIAN_FRONTEND=noninteractive

# Installe Node.js (requis pour Claude Code) et les outils de base
RUN apt-get update && apt-get install -y \
    curl \
    wget gnupg ca-certificates \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

# Installe Claude Code
RUN npm install -g @anthropic-ai/claude-code

# Définit le dossier de travail
WORKDIR /app

# Copie les fichiers de configuration du projet
COPY pyproject.toml ./
COPY src/ ./src/

# Installe les dépendances Python du projet, outils de dev et client Apify (collecte
# Homegate / ImmoScout24 par le gestionnaire de collecte) compris
RUN pip install --no-cache-dir -e '.[dev,apify]'

# Installe les navigateurs pour Playwright (nécessaire pour le scraping)
RUN playwright install --with-deps chromium

# Garde le conteneur en vie
CMD ["sleep", "infinity"]