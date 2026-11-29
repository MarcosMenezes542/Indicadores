// Monta o site publicado (pasta dist/):
//   /          -> página de download (site/index.html)
//   /app/      -> o aplicativo em versão web (iPhone)
//   /Palco.apk -> o aplicativo Android
import { cpSync, existsSync, mkdirSync, rmSync } from 'node:fs';

rmSync('dist', { recursive: true, force: true });
mkdirSync('dist');
cpSync('site', 'dist', { recursive: true });
cpSync('www', 'dist/app', { recursive: true });
if (!existsSync('dist/Palco.apk')) {
  console.warn('AVISO: site/Palco.apk não encontrado. O botão do Android ficará sem arquivo.');
}
console.log('Site montado em dist/');
