"""
Pipeline de inferencia: TTA N=4 + ensamble ponderado (CNN + Transformers) + umbrales.
Réplica del ensamble heterogéneo evaluado en el conjunto de prueba (91,44 %).
"""
import numpy as np
import tensorflow as tf
from PIL import Image
from models import obtener_modelos, obtener_umbrales, CLASES


def preprocesar(img_rgb: np.ndarray) -> tf.Tensor:
    """
    Redimensiona a 224x224 y convierte a tensor float32 [0, 255].
    El modelo ya incluye su capa de preprocess_input internamente.
    shortcut: la imagen llega decodificada con PIL (necesario para EXIF) y en el entrenamiento
    las CNN usaron el decodificador JPEG de TensorFlow; la diferencia media en probabilidades es
    < 0,01 y no cambió decisiones en la verificación. Decodificar con tf.io si se requiere réplica exacta.
    """
    img = tf.cast(img_rgb, tf.float32)
    img = tf.image.resize(img, [224, 224])
    img = tf.clip_by_value(img, 0.0, 255.0)
    return tf.expand_dims(img, 0)  # [1, 224, 224, 3]


def predecir_con_tta(modelo, tensor_base: tf.Tensor) -> np.ndarray:
    """
    Aplica 4 transformaciones TTA a la imagen base y promedia las 4
    predicciones resultantes.

    Args:
        modelo: modelo Keras
        tensor_base: tensor [1, 224, 224, 3]

    Returns:
        probabilidades promedio [3]
    """
    versiones = tf.concat([
        tensor_base,                                # original
        tf.image.flip_left_right(tensor_base),      # flip horizontal
        tf.image.rot90(tensor_base, k=1),           # rotación 90°
        tf.image.rot90(tensor_base, k=3),           # rotación 270°
    ], axis=0)
    return np.mean(modelo(versiones, training=False).numpy(), axis=0)


def predecir_con_tta_torch(modelo, transform, img_rgb: np.ndarray) -> np.ndarray:
    """Mismas 4 vistas TTA para los Transformers (PyTorch), con el preprocesamiento de timm."""
    import torch
    x = transform(Image.fromarray(img_rgb)).unsqueeze(0)   # [1, 3, 224, 224]
    versiones = torch.cat([x, torch.flip(x, [3]), torch.rot90(x, 1, [2, 3]), torch.rot90(x, 3, [2, 3])])
    with torch.no_grad():
        return modelo(versiones).float().softmax(1).mean(0).numpy()


def aplicar_ensemble(probs_por_modelo: dict) -> np.ndarray:
    """Promedio ponderado con los pesos aprendidos en validación (ensamble_despliegue.json)."""
    modelos = obtener_modelos()
    probs_final = np.zeros(len(CLASES))
    peso_total = 0

    for nombre, probs in probs_por_modelo.items():
        peso = modelos[nombre]['peso']
        probs_final += probs * peso
        peso_total += peso

    return probs_final / peso_total


def aplicar_umbrales(probs: np.ndarray) -> int:
    """
    Aplica umbrales por clase (elegidos en validación) para priorizar la detección de CBSD.
    """
    umbral_cbsd, umbral_cmd = obtener_umbrales()
    clase = int(np.argmax(probs))

    if probs[0] >= umbral_cbsd:
        clase = 0  # CBSD
    elif probs[1] >= umbral_cmd and clase != 0:
        clase = 1  # CMD

    return clase


def predecir(img_rgb: np.ndarray) -> dict:
    """
    Pipeline completo: TTA N=4 + Ensemble ponderado + Umbrales.

    Returns:
        dict con 'clase', 'probabilidades' y 'confianza'
    """
    tensor_base = preprocesar(img_rgb)
    modelos = obtener_modelos()

    probs_por_modelo = {}
    for nombre, data in modelos.items():
        if data['tipo'] == 'torch':
            probs_por_modelo[nombre] = predecir_con_tta_torch(data['modelo'], data['transform'], img_rgb)
        else:
            probs_por_modelo[nombre] = predecir_con_tta(data['modelo'], tensor_base)

    probs_ensemble = aplicar_ensemble(probs_por_modelo)
    clase_idx = aplicar_umbrales(probs_ensemble)

    return {
        'clase': CLASES[clase_idx],
        'probabilidades': {
            CLASES[i]: float(probs_ensemble[i]) for i in range(len(CLASES))
        },
        'confianza': float(probs_ensemble[clase_idx]),
        # clase que elige cada red por separado (para detectar desacuerdo)
        'votos': {nombre: CLASES[int(np.argmax(p))] for nombre, p in probs_por_modelo.items()},
    }