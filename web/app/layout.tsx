import type { Metadata, Viewport } from "next";
import { Geist, Lora } from "next/font/google";
import "./globals.css";
import "@/features/ui-layout/classic/classic.css";
import "@/features/ui-layout/modern/modern.css";
import ThemeScript from "@/components/ThemeScript";
import LanguageScript from "@/components/LanguageScript";
import ToastViewport from "@/components/common/ToastViewport";
import MotionProvider from "@/components/common/MotionProvider";
import SettingsReturnTracker from "@/components/settings/SettingsReturnTracker";
import AudienceGate from "@/components/auth/AudienceGate";
import { WorkspaceNavigation } from "@/components/workspaces/WorkspaceNavigation";
import { AppShellProvider } from "@/context/AppShellContext";
import { I18nClientBridge } from "@/i18n/I18nClientBridge";
import { DEFAULT_LANGUAGE } from "@/i18n/languages";
import { PRODUCT_IDENTITY } from "@/lib/productIdentity";

// Geist matches the public site (deeptutor.info) and stays crisp at the
// small UI sizes the composer/toolbars use, unlike the rounder Jakarta.
const fontSans = Geist({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-sans",
});

const fontSerif = Lora({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-serif",
});

export const viewport: Viewport = { interactiveWidget: "resizes-content" };

export const metadata: Metadata = {
  title: {
    default: PRODUCT_IDENTITY.applicationTitle,
    template: `%s · ${PRODUCT_IDENTITY.titleSuffix}`,
  },
  applicationName: PRODUCT_IDENTITY.displayName,
  description: PRODUCT_IDENTITY.description,
  openGraph: {
    type: "website",
    title: PRODUCT_IDENTITY.applicationTitle,
    description: PRODUCT_IDENTITY.subtitle,
  },
  twitter: {
    card: "summary",
    title: PRODUCT_IDENTITY.applicationTitle,
    description: PRODUCT_IDENTITY.subtitle,
  },
  icons: {
    icon: [
      {
        url: PRODUCT_IDENTITY.faviconSrc,
        sizes: "32x32",
        type: "image/svg+xml",
      },
    ],
    apple: PRODUCT_IDENTITY.faviconSrc,
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  // Server output is always the explicit default locale and direction;
  // `LanguageScript` + `I18nProvider` replace them once the stored choice is
  // known, so SSR never guesses and never contradicts the client.
  return (
    <html
      lang={DEFAULT_LANGUAGE}
      dir="ltr"
      suppressHydrationWarning
      data-scroll-behavior="smooth"
      className={`${fontSans.variable} ${fontSerif.variable}`}
    >
      <head>
        <ThemeScript />
        <LanguageScript />
      </head>
      <body
        className="font-sans bg-[var(--background)] text-[var(--foreground)]"
        suppressHydrationWarning
      >
        <AppShellProvider>
          <SettingsReturnTracker />
          <MotionProvider>
            {/* i18n sits *above* the gate on purpose. The bridge is what loads a
                non-English catalog and switches the instance; nested inside the
                gate, it never mounted while the gate was showing — so the one
                screen a reader has to understand before anything else was the
                one screen rendered in English, over an RTL document whose
                `lang` the head script had already set to `fa-IR`. */}
            <I18nClientBridge>
              {/* Above the routes *and* above the navigation, not inside one:
                  the age declaration is a product boundary, so it must cover the
                  workspace, the settings pages and the admin pages alike rather
                  than whichever group remembered it.

                  The navigation belongs inside it because it is chrome that
                  queries. Sitting outside, it kept polling its own protected
                  endpoints while an unacknowledged account was still reading the
                  declaration, and every answer was a refusal the person could not
                  see or act on. */}
              <AudienceGate>
                <WorkspaceNavigation />
                {children}
              </AudienceGate>
            </I18nClientBridge>
          </MotionProvider>
          <ToastViewport />
        </AppShellProvider>
      </body>
    </html>
  );
}
