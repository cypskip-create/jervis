// Capacitor native iOS & Android wrapper configuration.
// Build web bundle first (`npm run build`), then wrap natively:
//   npm i -D @capacitor/cli @capacitor/core @capacitor/ios @capacitor/android
//   npx cap add ios && npx cap add android && npx cap sync
const config = {
  appId: 'com.jervis.terminal.mobile',
  appName: 'Jervis Terminal',
  webDir: 'dist',
  server: {
    androidScheme: 'https',
    iosScheme: 'capacitor',
    cleartext: true,
  },
  ios: {
    contentInset: 'automatic',
  },
};

export default config;
