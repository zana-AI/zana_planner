import mark from './xaana.svg';

interface AppLogoProps {
  size?: number;
  title?: string;
}

export function AppLogo({ size = 28, title = 'Xaana' }: AppLogoProps) {
  return <img className="ui-app-logo" width={size} height={size} src={mark} alt={title} />;
}
