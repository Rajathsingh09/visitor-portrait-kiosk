import "./style.css";

export const metadata = {
  title: "Visitor Portrait · Custom Katte",
  description: "Take a photo and watch a pen plotter draw your portrait.",
};

export const viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
  userScalable: false,
  themeColor: "#E7DBC3",
};

export default function RootLayout({ children }) {
  return <html lang="en">
    <body>{children}</body>
  </html>;
}
