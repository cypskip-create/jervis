import React from 'react';
import ReactDOM from 'react-dom/client';
import './styles/t3-ios.css';
import App from './App';

if ('serviceWorker' in navigator && window.location.pathname.startsWith('/mobile')) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/mobile/sw.js', { scope: '/mobile/' }).catch(() => {});
  });
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
