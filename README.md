# Sistema de Transporte Urbano de Lavalleja

Mapa 3D de Minas. El visor consulta al [backend de transporte](https://github.com/IntendenciaDeLavalleja/sistema-de-transporte-de-lavalleja-backend) para mostrar líneas publicadas, paradas, horarios y posiciones. El panel de administración se sirve en el dominio del backend.

## Despliegue en Coolify

Usá dos aplicaciones. Configurá primero los servicios privados y el backend según la [guía de despliegue de la IDL](https://github.com/IntendenciaDeLavalleja/sistema-de-transporte-de-lavalleja-backend/blob/main/docs/COOLIFY.md).

| Ajuste | Visor | Backend y panel |
| --- | --- | --- |
| Rama y método | `main` · Dockerfile | `main` · Dockerfile |
| Base Directory | `/` | `/` |
| Dockerfile Location | `/Dockerfile` | `/Dockerfile` |
| Puerto interno | `80` | `5000` |
| Health check | `/health` | `/health/ready` |

1. Asigná a cada aplicación un dominio HTTPS propio, con redirección a HTTPS en el proxy.
2. En el frontend definí **VITE_API_URL** como argumento de compilación con el origen público del backend, por ejemplo `https://api-transporte.example.org`. Se admite el sufijo `/api`. Reconstruí la imagen al cambiar el dominio. Las variables VITE son públicas.
3. En el backend configurá **FRONTEND_URL** y **CORS_ORIGINS** con el origen del visor, por ejemplo `https://transporte.example.org`. Reemplazá ambos dominios de ejemplo. El navegador solo realiza solicitudes públicas a la API desde el visor.
4. Comprobá la respuesta de `/health`, abrí el mapa y verificá que la consulta al backend `/api/lines` funcione desde ese origen. El catálogo de una instalación nueva comienza vacío. Cargá o importá las líneas y publicalas desde el panel.

El build comprueba el manifiesto, los modelos comprimidos, la ortofoto y los metadatos. La imagen de Nginx contiene todo el mapa y configura la política de conexiones del navegador con la URL de compilación. Dejá libre de montajes `/usr/share/nginx/html`. Las rutas de administración y de API quedan reservadas al backend.

## Desarrollo

Usá Node.js 24. Con el backend local en el puerto 8182, dejá `VITE_API_URL` sin definir para usar el proxy local de Vite. Para otro servidor, copiá [.env.example](.env.example) como `.env.local` y adaptá el origen.

```sh
npm ci
npm run dev
```

Abrí [localhost:8180](http://localhost:8180). Para generar la imagen con un origen de ejemplo ejecutá lo siguiente desde la raíz.

```sh
docker build --build-arg VITE_API_URL=https://api-transporte.example.org -t transporte-visor .
```

## Prueba de ambos repositorios

Con los dos repositorios en carpetas hermanas y sus nombres originales, instalá las dependencias del visor con `npm ci`. En Windows con PowerShell 7, Docker Compose, Edge y OpenSSL (incluido con Git para Windows), ejecutá la prueba integrada.

```powershell
pwsh -NoProfile -File scripts/test-despliegue.ps1
```

El script crea contenedores aislados con MariaDB, Redis y un buzón local. Genera las claves y el certificado de prueba, verifica el acceso con segundo factor, publica una línea de prueba y controla la navegación 3D. Al terminar elimina los contenedores de prueba y el certificado temporal. Usá `-Backend` para indicar otra carpeta y `-Catalogo` para probar una importación privada de borradores. Mantené los archivos de traslado fuera del repositorio.

## Actualización opcional de la ciudad

El mapa ya procesado vive en `map/city`. El procesador geográfico se ejecuta por separado y no interviene en el despliegue. Revisá las [fuentes y atribuciones](ATTRIBUTIONS.md) antes de actualizarlo.

```sh
docker compose -f compose.processor.yaml run --rm --build processor python -m app.cli build-all --area pilot --resume
docker compose -f compose.processor.yaml run --rm processor python -m app.cli build-all --area minas --resume --workers 4
```

Tras validar la cobertura, actualizá en `map/city` el manifiesto de `outputs` y sus archivos referenciados. Conservá los modelos GLB en gzip con extensión `.glb.gz`, incluidos los de la ortofoto, las variantes de detalle y la vista general. Copiá las etiquetas, imágenes y metadatos conservando las rutas relativas. Actualizá `map/reports/summary.json` y `map/reports/progress.json`. Si cambia el terreno o la red vial, sincronizá también `terrain/` en el backend. Validá ambas imágenes con la prueba integrada antes de publicar.
