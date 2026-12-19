import { Inter_400Regular } from '@expo-google-fonts/inter/400Regular';
import { Inter_500Medium } from '@expo-google-fonts/inter/500Medium';
import { Inter_600SemiBold } from '@expo-google-fonts/inter/600SemiBold';
import { JetBrainsMono_500Medium } from '@expo-google-fonts/jetbrains-mono/500Medium';
import { BlurTargetView } from 'expo-blur';
import { useFonts } from 'expo-font';
import { Stack } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { type ComponentRef, useEffect, useRef } from 'react';
import { View } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';

import { BackendLink } from '../components/BackendLink';
import { C } from '../theme';
import { Toaster } from '../ui/chrome';
import { EdgeSwipe, Panel } from '../ui/Panel';

SplashScreen.preventAutoHideAsync().catch(() => {});

export default function RootLayout() {
  const world = useRef<ComponentRef<typeof View> | null>(null);
  const [loaded, error] = useFonts({ Inter_400Regular, Inter_500Medium, Inter_600SemiBold, JetBrainsMono_500Medium });

  useEffect(() => {
    if (loaded || error) SplashScreen.hideAsync().catch(() => {});
  }, [loaded, error]);

  if (!loaded && !error) return null;

  return (
    <GestureHandlerRootView style={{ flex: 1, backgroundColor: C.bg }}>
      <StatusBar style="light" />
      <BackendLink />
      {/* everything the frosted menu blurs lives inside this target */}
      <BlurTargetView ref={world} style={{ flex: 1, backgroundColor: C.bg }}>
        <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: C.bg }, animation: 'fade' }}>
          <Stack.Screen name="index" />
          <Stack.Screen name="live" />
          <Stack.Screen name="settings" />
        </Stack>
      </BlurTargetView>
      <EdgeSwipe />
      <Panel target={world} />
      <Toaster />
    </GestureHandlerRootView>
  );
}
