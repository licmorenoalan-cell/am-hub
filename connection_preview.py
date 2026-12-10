"""Private hosting preview: no production imports, database, env fallback or sends."""
import streamlit as st
from connection_check import HOST, PORT, SENDER, check, readiness

st.set_page_config(page_title='AM Hub · Conexión de prueba', page_icon='🔌')
st.title('AM Hub · Conexión de prueba')
st.caption('Preview aislado · versión connection-preview-2')
st.info('Sólo valida conexión y autenticación. No accede a tarjetas o bases de datos. La prueba única separada requiere reserva del root y confirmación manual.')
st.write('Proveedor: Zoho CPaaS / ZeptoMail')
st.write(f'Servidor: {HOST}:{PORT} · TLS con certificado verificado')
st.write(f'Remitente previsto: AM Hub | AM Consultora <{SENDER}>')
st.caption('La autenticación SMTP no demuestra entrega ni autorización del remitente.')
try:
    config = st.secrets['connection_preview']
except Exception:
    config = {}
status = readiness(config)
if status == 'disabled':
    st.warning('Validación desactivada. Falta completar la configuración privada del preview.')
elif status == 'credential_required':
    st.warning('Falta ingresar la credencial del agente AM-Hub en el gestor de secretos del hosting.')
else:
    st.success('Configuración disponible. La credencial no se muestra en esta pantalla.')

if st.button('Comprobar conexión sin enviar', disabled=status != 'ready'):
    # Explicit click only: no check on startup, refresh or secret configuration.
    st.session_state['last_check'] = check(config)
messages = {
    'authenticated_no_mail_sent': 'Autenticación confirmada. No se envió ningún correo.',
    'authentication_rejected': 'El proveedor rechazó la autenticación. No se envió ningún correo.',
    'connection_not_confirmed': 'No se pudo confirmar la conexión. No se envió ningún correo.',
    'credential_required': 'Falta la credencial de prueba.',
    'disabled': 'Validación desactivada.',
}
if 'last_check' in st.session_state:
    st.write('Resultado de la última comprobación solicitada:')
    st.write(messages.get(st.session_state['last_check'], 'Sin resultado confirmado.'))
from single_trial import Runtime, render
@st.cache_resource
def trial_runtime():
    return Runtime()
render(st, config, trial_runtime())
