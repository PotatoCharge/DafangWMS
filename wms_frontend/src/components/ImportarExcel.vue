<template>
  <div class="card fade-in">
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px;">
      <h2 style="margin:0;">📦 Importar Manifiesto de China</h2>
      <button class="btn-outline" @click="$emit('cerrar')">Cerrar ✖</button>
    </div>

    <!-- SELECTOR DE MODO DE IMPORTACIÓN -->
    <div style="display: flex; gap: 10px; margin-bottom: 20px;">
      <button 
        type="button"
        :class="modoImportacion === 'zip' ? 'btn-primary' : 'btn-outline'" 
        @click="modoImportacion = 'zip'; error = null; resultado = null;"
        style="flex: 1; padding: 12px;"
      >
        ⚡ Paquete Pre-procesado (.ZIP - Recomendado Servidor)
      </button>
      <button 
        type="button"
        :class="modoImportacion === 'excel' ? 'btn-primary' : 'btn-outline'" 
        @click="modoImportacion = 'excel'; error = null; resultado = null;"
        style="flex: 1; padding: 12px;"
      >
        📊 Excel Directo (Procesar en Servidor)
      </button>
    </div>

    <!-- MODO 1: SUBIR PAQUETE .ZIP PRE-PROCESADO EN PC -->
    <div v-if="modoImportacion === 'zip'" class="fade-in">
      <p class="text-slate">
        Sube el archivo <strong>.zip</strong> generado en tu PC con <code>preprocesar_local.py</code>. 
        <strong>No consume memoria RAM en el servidor y se importa al instante.</strong>
      </p>

      <div class="upload-area" style="margin-top: 15px; border: 2px dashed #0ea5e9; padding: 25px; border-radius: 8px; text-align: center; background: #f0f9ff;">
        <label style="font-weight: bold; color: #0369a1; display: block; margin-bottom: 8px; font-size: 16px;">
          📦 Seleccionar Paquete (.zip):
        </label>
        <input type="file" @change="handleZipUpload" accept=".zip" />
        <p v-if="archivoZip" style="margin-top: 10px; color:#0284c7; font-size:14px;">
          🗜️ <strong>{{ archivoZip.name }}</strong> ({{ formatoTamaño(archivoZip.size) }})
        </p>
      </div>

      <div class="action-area" style="margin-top: 20px;">
        <button class="btn-success w-full" @click="subirPaqueteZip" :disabled="cargando || !archivoZip" style="padding: 12px; font-size: 16px;">
          {{ cargando ? '⏳ Importando paquete...' : '⚡ Importar Paquete Instantáneo' }}
        </button>
      </div>
    </div>

    <!-- MODO 2: SUBIR EXCEL DIRECTO -->
    <div v-else class="fade-in">
      <p>Ingresa el contenedor y selecciona el archivo Excel. <strong>El sistema detectará la estructura automáticamente.</strong></p>

      <div class="input-group" style="margin-bottom: 15px;">
        <label style="font-weight: bold; color: #0f172a; display: block; margin-bottom: 5px;">N° Contenedor Interno:</label>
        <input type="text" v-model="contenedorManual" placeholder="Ej: 101, 244..." class="text-input" />
      </div>

      <div class="upload-area" style="margin-top: 10px; border: 2px dashed #cbd5e1; padding: 20px; border-radius: 8px; text-align: center; background: #f8fafc;">
        <label style="font-weight: bold; color: #334155; display: block; margin-bottom: 5px;">📊 Archivo Excel:</label>
        <input type="file" @change="handleFileUpload" accept=".xlsx, .xlsm" />
        <p v-if="archivo" style="margin-top: 10px; color:#0369a1; font-size:14px;">
          📄 <strong>{{ archivo.name }}</strong> ({{ formatoTamaño(archivo.size) }})
        </p>
      </div>

      <div class="upload-area" style="margin-top: 15px; border: 2px dashed #94a3b8; padding: 15px; border-radius: 8px; text-align: center; background: #f1f5f9;">
        <label style="font-weight: bold; color: #334155; display: block; margin-bottom: 5px;">📄 (Opcional) PDF de Comprobantes:</label>
        <input type="file" @change="handlePdfUpload" accept=".pdf" />
        <p v-if="archivoPdf" style="margin-top: 10px; color:#c2410c; font-size:14px;">
          Adjunto: <strong>{{ archivoPdf.name }}</strong> ({{ formatoTamaño(archivoPdf.size) }})
        </p>
      </div>

      <div style="margin-top: 15px; display: flex; align-items: center;">
        <input type="checkbox" id="procesarFotos" v-model="procesarFotosComprobantes" style="width: 18px; height: 18px; margin-right: 8px; cursor: pointer;">
        <label for="procesarFotos" style="cursor: pointer; color: #334155; font-size: 15px;">
          Extraer fotos de facturas (comprobantes) del Excel mediante OCR
        </label>
      </div>

      <div class="action-area" style="margin-top: 20px;">
        <button class="btn-primary w-full" @click="subirExcel" :disabled="cargando || !archivo || !contenedorManual.trim()" style="padding: 12px; font-size: 16px;">
          {{ cargando ? '⏳ Procesando con IA (puede tardar)...' : '🚀 Subir y Procesar' }}
        </button>
      </div>
    </div>

    <!-- Resultado detallado -->
    <div v-if="resultado && !cargando" class="alert success fade-in"
         style="padding: 15px; border-radius: 8px; margin-top: 20px; background-color: #f0fdf4; color: #166534; border: 1px solid #bbf7d0;">
      <h3 style="margin: 0 0 10px 0;">✅ {{ resultado.mensaje }}</h3>
      <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap:10px; margin-top:10px;">
        <div><strong>Facturas procesadas:</strong> {{ resultado.facturas_procesadas || 0 }}</div>
        <div><strong>Artículos extraídos:</strong> {{ resultado.articulos_procesados || 0 }}</div>
        <div><strong>Clientes nuevos/actualizados:</strong> {{ resultado.clientes_creados || 0 }}</div>
        <div v-if="resultado.duplicados_saltados"><strong>Duplicados omitidos:</strong> {{ resultado.duplicados_saltados }}</div>
      </div>
    </div>

    <!-- Mensaje de Error -->
    <div v-if="error && !cargando" class="alert error fade-in"
         style="padding: 15px; border-radius: 8px; margin-top: 20px; background-color: #fef2f2; color: #991b1b; border: 1px solid #fecaca;">
      <h3 style="margin: 0;">❌ {{ error }}</h3>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue';
import axios from 'axios';

const props = defineProps({ backendUrl: String });
const emit = defineEmits(['cerrar', 'recargar']);

const MAX_MB = 1000;

const modoImportacion = ref('zip');
const archivoZip = ref(null);

const archivo = ref(null);
const archivoPdf = ref(null);
const cargando = ref(false);
const resultado = ref(null);
const error = ref(null);
const contenedorManual = ref('');
const procesarFotosComprobantes = ref(true);

const formatoTamaño = (bytes) => {
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
};

const handleZipUpload = (event) => {
  const file = event.target.files[0];
  if (!file) return;
  if (!file.name.toLowerCase().endsWith('.zip')) {
    error.value = 'Debes seleccionar un archivo .zip válido.';
    archivoZip.value = null;
    return;
  }
  archivoZip.value = file;
  resultado.value = null;
  error.value = null;
};

const subirPaqueteZip = async () => {
  if (!archivoZip.value) return;
  cargando.value = true;
  resultado.value = null;
  error.value = null;

  const formData = new FormData();
  formData.append('file', archivoZip.value);

  try {
    const response = await axios.post(
      `${props.backendUrl}/api/inventario/upload-paquete/`,
      formData,
      { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 5 * 60 * 1000 }
    );
    resultado.value = response.data;
    emit('recargar');
  } catch (err) {
    error.value = err.response?.data?.detail || err.message || 'Error al importar el paquete ZIP.';
  } finally {
    cargando.value = false;
  }
};

const handleFileUpload = (event) => {
  const file = event.target.files[0];
  if (!file) return;
  if (file.size > MAX_MB * 1024 * 1024) {
    error.value = `El archivo Excel es demasiado grande. Máximo permitido: ${MAX_MB} MB.`;
    archivo.value = null;
    return;
  }
  const ext = file.name.toLowerCase().split('.').pop();
  if (!['xlsx', 'xlsm'].includes(ext)) {
    error.value = `Extensión '${ext}' no permitida. Solo .xlsx / .xlsm.`;
    archivo.value = null;
    return;
  }
  archivo.value = file;
  resultado.value = null;
  error.value = null;
};

const handlePdfUpload = (event) => {
  const file = event.target.files[0];
  if (!file) {
    archivoPdf.value = null;
    procesarFotosComprobantes.value = true;
    return;
  }
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    error.value = 'El archivo de comprobantes debe ser un PDF.';
    event.target.value = '';
    return;
  }
  archivoPdf.value = file;
  procesarFotosComprobantes.value = false;
  error.value = null;
};

const subirExcel = async () => {
  if (!archivo.value || !contenedorManual.value.trim()) {
    error.value = "Por favor, ingresa el número de contenedor y selecciona el archivo Excel.";
    return;
  }
  cargando.value = true;
  resultado.value = null;
  error.value = null;

  const formData = new FormData();
  formData.append('file', archivo.value);
  formData.append('contenedor_manual', contenedorManual.value.trim());
  formData.append('col_desc', 5); 
  formData.append('col_qty', 6);
  formData.append('procesar_fotos_comprobantes', procesarFotosComprobantes.value.toString());
  if (archivoPdf.value) {
    formData.append('pdf_file', archivoPdf.value);
  }

  try {
    const response = await axios.post(
      `${props.backendUrl}/api/inventario/upload-excel/`,
      formData,
      { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 10 * 60 * 1000 }
    );
    resultado.value = response.data;
    emit('recargar');
  } catch (err) {
    error.value = err.response?.data?.detail || err.message || 'Error de conexión con el servidor.';
  } finally {
    cargando.value = false;
  }
};
</script>