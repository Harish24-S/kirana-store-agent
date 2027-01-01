// Dev only: the page comes from Vite, the API from server/main.py (make dev starts both).
const server = `http://127.0.0.1:${process.env.PORT || 8000}`;

export default { server: { proxy: { "/api": server, "/healthz": server } } };
