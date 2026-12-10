#!/bin/bash
# T'O EPK - encendido y apagado automatico del servidor. Se corre UNA vez en Cloud Shell (consola de Google Cloud,
# boton ">_" arriba a la derecha):
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/imfjsp/toepk-pack/main/servidor/encendido/instalar.sh)
#
# Hace:
#   1. una cuenta de servicio que SOLO puede ver y encender la VM toepk-server (rol propio puesto en la VM);
#   2. el "timbre" en Cloud Run (toepk-encender): pagina para encender y la direccion que usa el boton del juego;
#   3. el vigia en la VM: al encender prende Minecraft en Pterodactyl, y sin jugadores apaga la VM.
# Pide la clave de API del panel (Pterodactyl > tu cuenta > Credenciales de API); va directo a la VM.
# Se puede volver a correr sin problema (actualiza lo que ya existe).
set -euo pipefail
VM=toepk-server
ZONE=southamerica-west1-a
REGION=us-central1
FN=toepk-encender
PANEL=https://34-176-132-83.sslip.io
SERVER_ID=217c29d3
MC_HOST=34.176.132.83
MINUTOS=${MINUTOS:-15}
BASE=https://raw.githubusercontent.com/imfjsp/toepk-pack/main/servidor/encendido

paso() { printf '\n\033[1;35m== %s\033[0m\n' "$*"; }

paso "Buscando el proyecto de la VM $VM"
PROJECT=$(gcloud config get-value project 2>/dev/null || true)
if [ -z "$PROJECT" ] || ! gcloud compute instances describe "$VM" --zone "$ZONE" --project "$PROJECT" >/dev/null 2>&1; then
  PROJECT=""
  for p in $(gcloud projects list --format='value(projectId)'); do
    if gcloud compute instances describe "$VM" --zone "$ZONE" --project "$p" >/dev/null 2>&1; then PROJECT=$p; break; fi
  done
fi
[ -n "$PROJECT" ] || { echo "No encontre la VM $VM en tus proyectos."; exit 1; }
gcloud config set project "$PROJECT" >/dev/null
echo "Proyecto: $PROJECT"

paso "1/5 Activando los servicios de Google (la primera vez tarda un poco)"
gcloud services enable compute.googleapis.com cloudfunctions.googleapis.com run.googleapis.com \
  cloudbuild.googleapis.com artifactregistry.googleapis.com iam.googleapis.com >/dev/null

paso "2/5 Cuenta que solo puede encender la VM"
SA="$FN@$PROJECT.iam.gserviceaccount.com"
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "$FN" --display-name="T'O EPK: solo ver y encender toepk-server" >/dev/null
if ! gcloud iam roles describe toepkVmStarter --project "$PROJECT" >/dev/null 2>&1; then
  gcloud iam roles create toepkVmStarter --project "$PROJECT" --title="Encender toepk-server" \
    --description="Ver el estado y encender la VM del servidor de T'O EPK" \
    --permissions=compute.instances.get,compute.instances.start --stage=GA >/dev/null
fi
for i in 1 2 3 4 5; do   # la cuenta recien creada a veces tarda unos segundos en existir para IAM
  gcloud compute instances add-iam-policy-binding "$VM" --zone "$ZONE" --member="serviceAccount:$SA" \
    --role="projects/$PROJECT/roles/toepkVmStarter" >/dev/null 2>&1 && break
  sleep 10
done

paso "3/5 Publicando el timbre (Cloud Run, gratis con este uso)"
SRC=$(mktemp -d)
curl -fsSL "$BASE/funcion/main.py" -o "$SRC/main.py"
curl -fsSL "$BASE/funcion/requirements.txt" -o "$SRC/requirements.txt"
deploy() {
  gcloud functions deploy "$FN" --gen2 --region="$REGION" --runtime=python312 --source="$SRC" --entry-point=main \
    --trigger-http --allow-unauthenticated --service-account="$SA" --memory=256Mi --max-instances=1 --timeout=60s \
    --set-env-vars="PROJECT=$PROJECT,ZONE=$ZONE,VM=$VM,MC_HOST=$MC_HOST" --quiet
}
if ! deploy; then
  echo "Fallo la compilacion: le doy a Cloud Build el permiso que pide Google y reintento..."
  PN=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$PN-compute@developer.gserviceaccount.com" \
    --role=roles/cloudbuild.builds.builder --condition=None >/dev/null
  sleep 30
  deploy
fi
URL=$(gcloud functions describe "$FN" --gen2 --region="$REGION" --format='value(serviceConfig.uri)')

paso "4/5 Encendiendo la VM para instalar el vigia"
if [ "$(gcloud compute instances describe "$VM" --zone "$ZONE" --format='value(status)')" != RUNNING ]; then
  gcloud compute instances start "$VM" --zone "$ZONE" >/dev/null
  echo "Esperando que arranque..."; sleep 40
fi
echo "Probando la conexion SSH (la primera vez crea una llave: puedes dejar la frase vacia con Enter)."
gcloud compute ssh "$VM" --zone "$ZONE" --command "true"

paso "5/5 Vigia en la VM"
echo "Pega la clave de API del panel de Pterodactyl (empieza con ptlc_). No se ve al escribir:"
read -rs KEY; echo
[ -n "$KEY" ] || { echo "Sin clave no puedo instalar el vigia."; exit 1; }
printf '%s\n' "$KEY" | gcloud compute ssh "$VM" --zone "$ZONE" \
  --command "curl -fsSL $BASE/vm/instalar-vm.sh -o /tmp/instalar-vm.sh && sudo bash /tmp/instalar-vm.sh '$PANEL' '$SERVER_ID' '$MINUTOS'"
unset KEY

printf '\n\033[1;32mListo.\033[0m\n'
echo "Pagina para encender (pasala a tus amigos):"
echo "   $URL"
echo "Estado en JSON (para el boton del juego): $URL/?accion=estado"
echo "La VM se apaga sola tras $MINUTOS min sin jugadores. Para trabajar sin que se apague, en la VM:"
echo "   sudo touch /etc/toepk/no-apagar      (y sudo rm /etc/toepk/no-apagar al terminar)"
