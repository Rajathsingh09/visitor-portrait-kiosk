import "./style.css";

export const metadata = {
  title: "Visitor Portrait",
  description: "Take a photo and watch it become a pen portrait.",
};

export default function RootLayout({ children }) {
  return <html lang="en"><body>{children}</body></html>;
}
