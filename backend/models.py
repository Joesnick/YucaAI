"""
Carga y gestión del ensamble heterogéneo (CNN + Transformers).

La configuración (modelos, pesos y umbrales) sale de models/ensamble_despliegue.json,
generado en el entrenamiento a partir del conjunto de VALIDACIÓN.
"""
import json
import os

import tensorflow as tf

CLASES = ['cbsd', 'cmd', 'healthy']
ENSAMBLE = 'Heterogéneo CNN+Transformer (pesos+umbrales en val)'

# Modelos PyTorch (timm): nombre en el JSON -> arquitectura usada al entrenar
TRANSFORMERS = {
    'ViT-S16': 'vit_small_patch16_224.augreg_in21k_ft_in1k',
    'Swin-T': 'swin_tiny_patch4_window7_224.ms_in1k',
}

UMBRAL_CBSD = None
UMBRAL_CMD = None

# Cache global de modelos (se cargan una sola vez al inicio)
_modelos_cargados = {}


def _cargar_transformer(nombre, ruta):
    import timm
    import torch
    modelo = timm.create_model(TRANSFORMERS[nombre], pretrained=False, num_classes=len(CLASES), drop_rate=0.3)
    modelo.load_state_dict(torch.load(ruta, map_location='cpu'))
    modelo.eval()
    transform = timm.data.create_transform(**timm.data.resolve_model_data_config(modelo), is_training=False)
    return modelo, transform


def cargar_modelos(base_path: str = "models"):
    """Carga los modelos con peso > 0 del ensamble. Se llama al iniciar el servidor."""
    global UMBRAL_CBSD, UMBRAL_CMD
    ruta_cfg = os.path.join(base_path, 'ensamble_despliegue.json')
    if not os.path.exists(ruta_cfg):
        raise FileNotFoundError(f"No se encontró la configuración del ensamble: {ruta_cfg}")
    with open(ruta_cfg, encoding='utf-8') as f:
        cfg = json.load(f)['ensambles'][ENSAMBLE]
    UMBRAL_CBSD, UMBRAL_CMD = cfg['umbral_cbsd'], cfg['umbral_cmd']

    for nombre, peso in zip(cfg['modelos'], cfg['pesos']):
        if peso <= 0:
            print(f"Omitiendo {nombre} (peso 0 en el ensamble)")
            continue
        es_torch = nombre in TRANSFORMERS
        ruta = os.path.join(base_path, f"{nombre}.pt" if es_torch else f"{nombre}.keras")
        if not os.path.exists(ruta):
            raise FileNotFoundError(f"No se encontró el modelo: {ruta}")
        print(f"Cargando {nombre} (peso {peso})...")
        if es_torch:
            modelo, transform = _cargar_transformer(nombre, ruta)
            _modelos_cargados[nombre] = {'tipo': 'torch', 'modelo': modelo, 'transform': transform, 'peso': peso}
        else:
            _modelos_cargados[nombre] = {'tipo': 'keras', 'modelo': tf.keras.models.load_model(ruta), 'peso': peso}
    print(f"Total: {len(_modelos_cargados)} modelos cargados · umbrales cbsd={UMBRAL_CBSD} cmd={UMBRAL_CMD}")


def obtener_modelos():
    return _modelos_cargados


def obtener_umbrales():
    return UMBRAL_CBSD, UMBRAL_CMD
