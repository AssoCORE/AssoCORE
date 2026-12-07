#!/bin/bash
# Create Kubernetes secrets from environment variables
# This script reads credentials from .env file and creates Kubernetes secrets

set -e

NAMESPACE="assocore"
ENV_FILE="k8s/.env"
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

# Check if .env file exists
if [ ! -f "$ENV_FILE" ]; then
    echo -e "${RED}Error: .env file not found at $ENV_FILE${NC}"
    echo -e "${YELLOW}Copy .env.example to .env and fill in your credentials:${NC}"
    echo "  cp k8s/.env.example k8s/.env"
    echo "  nano k8s/.env"
    exit 1
fi

# Load environment variables from .env file
echo -e "${YELLOW}Loading credentials from $ENV_FILE...${NC}"
set -a
source "$ENV_FILE"
set +a

# Validate required variables
REQUIRED_VARS=(
    "MARIADB_ROOT_PASSWORD"
    "MARIADB_DATABASE"
    "MARIADB_USER"
    "MARIADB_PASSWORD"
    "NEXTCLOUD_DB_NAME"
    "NEXTCLOUD_DB_USER"
    "NEXTCLOUD_DB_PASSWORD"
    "NEXTCLOUD_ADMIN_USER"
    "NEXTCLOUD_ADMIN_PASSWORD"
    "GRAFANA_ADMIN_USER"
    "GRAFANA_ADMIN_PASSWORD"
    "TRAEFIK_DASHBOARD_USER"
    "TRAEFIK_DASHBOARD_PASSWORD"
)

if [ "$MARIADB_DATABASE" = "$NEXTCLOUD_DB_NAME" ] || [ "$MARIADB_USER" = "$NEXTCLOUD_DB_USER" ]; then
    echo -e "${RED}The application and Nextcloud need different databases and users (#373)${NC}"
    exit 1
fi

MISSING_VARS=()
for VAR in "${REQUIRED_VARS[@]}"; do
    if [ -z "${!VAR}" ]; then
        MISSING_VARS+=("$VAR")
    fi
done

if [ ${#MISSING_VARS[@]} -gt 0 ]; then
    echo -e "${RED}Error: Missing required environment variables:${NC}"
    for VAR in "${MISSING_VARS[@]}"; do
        echo "  - $VAR"
    done
    echo ""
    echo -e "${YELLOW}Please edit $ENV_FILE and set all required values.${NC}"
    echo -e "${YELLOW}Generate secure passwords with:${NC}"
    echo "  openssl rand -base64 32"
    exit 1
fi

# Check if kubectl is available
if ! command -v kubectl &> /dev/null; then
    echo -e "${RED}Error: kubectl is not installed${NC}"
    exit 1
fi

# Check if namespace exists
if ! kubectl get namespace $NAMESPACE &> /dev/null; then
    echo -e "${RED}Error: Namespace '$NAMESPACE' does not exist${NC}"
    echo -e "${YELLOW}Create it with: kubectl create namespace $NAMESPACE${NC}"
    exit 1
fi

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}Creating Kubernetes Secrets${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""

# Create MariaDB secret
echo -e "${YELLOW}Creating MariaDB secret...${NC}"
# MariaDB alone gets root; docker/mariadb/initdb creates the two databases and
# their users from the rest (#373).
kubectl create secret generic mariadb-secret \
    --from-literal=root-password="$MARIADB_ROOT_PASSWORD" \
    --from-literal=app-database="$MARIADB_DATABASE" \
    --from-literal=app-user="$MARIADB_USER" \
    --from-literal=app-password="$MARIADB_PASSWORD" \
    --from-literal=nextcloud-database="$NEXTCLOUD_DB_NAME" \
    --from-literal=nextcloud-user="$NEXTCLOUD_DB_USER" \
    --from-literal=nextcloud-password="$NEXTCLOUD_DB_PASSWORD" \
    --namespace="$NAMESPACE" \
    --dry-run=client -o yaml | kubectl apply -f -

echo -e "${GREEN}✓ MariaDB secret created/updated${NC}"
echo ""

# Create Backend database secret
echo -e "${YELLOW}Creating Backend database secret...${NC}"
DATABASE_URL="mysql+aiomysql://${MARIADB_USER}:${MARIADB_PASSWORD}@mariadb.assocore.svc.cluster.local:3306/${MARIADB_DATABASE}"

kubectl create secret generic backend-db-secret \
    --from-literal=database-url="$DATABASE_URL" \
    --namespace="$NAMESPACE" \
    --dry-run=client -o yaml | kubectl apply -f -

echo -e "${GREEN}✓ Backend database secret created/updated${NC}"
echo ""

# Create NextCloud secret
echo -e "${YELLOW}Creating NextCloud secret...${NC}"
kubectl create secret generic nextcloud-secret \
    --from-literal=mysql-database="$NEXTCLOUD_DB_NAME" \
    --from-literal=mysql-user="$NEXTCLOUD_DB_USER" \
    --from-literal=mysql-password="$NEXTCLOUD_DB_PASSWORD" \
    --from-literal=nextcloud-admin-user="$NEXTCLOUD_ADMIN_USER" \
    --from-literal=nextcloud-admin-password="$NEXTCLOUD_ADMIN_PASSWORD" \
    --namespace="$NAMESPACE" \
    --dry-run=client -o yaml | kubectl apply -f -

echo -e "${GREEN}✓ NextCloud secret created/updated${NC}"
echo ""

# Create Grafana secret
echo -e "${YELLOW}Creating Grafana secret...${NC}"
kubectl create secret generic grafana-admin \
    --from-literal=admin-user="$GRAFANA_ADMIN_USER" \
    --from-literal=admin-password="$GRAFANA_ADMIN_PASSWORD" \
    --namespace="$NAMESPACE" \
    --dry-run=client -o yaml | kubectl apply -f -

echo -e "${GREEN}✓ Grafana secret created/updated${NC}"
echo ""

# Create Traefik Dashboard Auth secret
echo -e "${YELLOW}Creating Traefik Dashboard Auth secret...${NC}"

# Check if htpasswd is available (preferred method)
if command -v htpasswd &> /dev/null; then
    # Generate htpasswd format
    HTPASSWD_ENTRY=$(htpasswd -nb "$TRAEFIK_DASHBOARD_USER" "$TRAEFIK_DASHBOARD_PASSWORD")
else
    # Fallback to openssl
    echo -e "${YELLOW}Note: htpasswd not found, using openssl (install apache2-utils for better security)${NC}"
    PASSWORD_HASH=$(openssl passwd -apr1 "$TRAEFIK_DASHBOARD_PASSWORD")
    HTPASSWD_ENTRY="${TRAEFIK_DASHBOARD_USER}:${PASSWORD_HASH}"
fi

kubectl create secret generic traefik-dashboard-auth-secret \
    --from-literal=users="$HTPASSWD_ENTRY" \
    --namespace="$NAMESPACE" \
    --dry-run=client -o yaml | kubectl apply -f -

echo -e "${GREEN}✓ Traefik Dashboard Auth secret created/updated${NC}"
echo ""

# Create the BFF shared secret, read by both the backend and the frontend.
# Generated when k8s/.env doesn't set it, and kept on re-runs: rotating it
# means restarting both deployments, which this script doesn't do.
echo -e "${YELLOW}Creating BFF shared secret...${NC}"
if [ -z "$BFF_SHARED_SECRET" ]; then
    BFF_SHARED_SECRET=$(kubectl get secret bff-secret --namespace="$NAMESPACE" \
        -o jsonpath='{.data.BFF_SHARED_SECRET}' 2>/dev/null | base64 -d || true)
fi
if [ -z "$BFF_SHARED_SECRET" ]; then
    BFF_SHARED_SECRET=$(openssl rand -hex 32)
fi

kubectl create secret generic bff-secret \
    --from-literal=BFF_SHARED_SECRET="$BFF_SHARED_SECRET" \
    --namespace="$NAMESPACE" \
    --dry-run=client -o yaml | kubectl apply -f -

echo -e "${GREEN}✓ BFF shared secret created/updated${NC}"
echo ""

# Collabora's log salt: its logs show salted hashes instead of file and user names,
# and a public default salt would let anyone hash candidate names to match them.
# Generated once and kept on re-runs, so the same name keeps the same hash.
echo -e "${YELLOW}Creating Collabora secret...${NC}"
COLLABORA_LOG_SALT=$(kubectl get secret collabora-secret --namespace="$NAMESPACE" \
    -o jsonpath='{.data.log-salt}' 2>/dev/null | base64 -d || true)
if [ -z "$COLLABORA_LOG_SALT" ]; then
    COLLABORA_LOG_SALT=$(od -An -N8 -tu8 /dev/urandom | tr -d ' ')
fi

kubectl create secret generic collabora-secret \
    --from-literal=log-salt="$COLLABORA_LOG_SALT" \
    --namespace="$NAMESPACE" \
    --dry-run=client -o yaml | kubectl apply -f -

echo -e "${GREEN}✓ Collabora secret created/updated${NC}"
echo ""

# Create the outgoing mail settings, read by the backend: the switch, the sender
# and the SMTP relay. Checked here, not with REQUIRED_VARS, so that a cluster
# can still be deployed with MAIL_ENABLED=false before the relay is known.
echo -e "${YELLOW}Creating mail secret...${NC}"
MAIL_ENABLED="${MAIL_ENABLED:-true}"
if [ "$MAIL_ENABLED" = "true" ] && { [ -z "$SMTP_HOST" ] || [ -z "$MAIL_FROM" ]; }; then
    echo -e "${RED}Error: MAIL_ENABLED=true needs SMTP_HOST and MAIL_FROM in $ENV_FILE${NC}"
    echo -e "${YELLOW}Fill in the SMTP relay, or set MAIL_ENABLED=false to deploy without mail.${NC}"
    exit 1
fi

kubectl create secret generic mail-secret \
    --from-literal=MAIL_ENABLED="$MAIL_ENABLED" \
    --from-literal=MAIL_FROM="$MAIL_FROM" \
    --from-literal=SMTP_HOST="$SMTP_HOST" \
    --from-literal=SMTP_PORT="${SMTP_PORT:-587}" \
    --from-literal=SMTP_STARTTLS="${SMTP_STARTTLS:-true}" \
    --from-literal=SMTP_USER="$SMTP_USER" \
    --from-literal=SMTP_PASSWORD="$SMTP_PASSWORD" \
    --namespace="$NAMESPACE" \
    --dry-run=client -o yaml | kubectl apply -f -

echo -e "${GREEN}✓ Mail secret created/updated (MAIL_ENABLED=$MAIL_ENABLED)${NC}"
echo ""

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}Secrets Created Successfully!${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo -e "${YELLOW}Verify secrets:${NC}"
echo "  kubectl get secrets -n $NAMESPACE"
echo ""
echo -e "${YELLOW}View secret details (base64 encoded):${NC}"
echo "  kubectl get secret mariadb-secret -n $NAMESPACE -o yaml"
echo ""
echo -e "${RED}⚠️  SECURITY REMINDER:${NC}"
echo "  - Never commit .env file to version control"
echo "  - Store production credentials securely"
echo "  - Rotate passwords regularly"
echo "  - Use sealed-secrets or external secret managers in production"
echo ""
