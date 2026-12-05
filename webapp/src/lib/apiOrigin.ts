import { parseWebApiOrigin } from './apiOriginConfig';

export const apiOrigin = parseWebApiOrigin(import.meta.env.VITE_API_ORIGIN, import.meta.env.PROD);
export const portfolioDemo = import.meta.env.VITE_PORTFOLIO_DEMO === 'true';
