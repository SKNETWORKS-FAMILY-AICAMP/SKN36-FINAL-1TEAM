import { useSearchParams } from 'react-router';

import Account from '../auth/Account';
import Calendar from '../calendar/Calendar';
import Radar from '../radar/Radar';
import PageHead from '../../shared/ui/PageHead';
import Tabs from '../../shared/ui/Tabs';
import Overview from './Overview';

const TABS = [
  ['projects', '내 프로젝트', Overview],
  ['calendar', '마케팅 캘린더', Calendar],
  ['radar', '피치 레이더', Radar],
  ['account', '개인 정보 수정', Account],
];

export default function Workspace() {
  const [params, setParams] = useSearchParams();
  const [tab, , View] = TABS.find(([key]) => key === params.get('tab')) ?? TABS[0];
  return (
    <>
      <PageHead label="YOUR BEAUTY BUSINESS" title="나의 워크스페이스">진행 중인 제품과 오늘 필요한 결정을 한 곳에서 확인하세요.</PageHead>
      <Tabs label="워크스페이스 메뉴" items={TABS} value={tab} onChange={(key) => setParams(key === 'projects' ? {} : { tab: key })} />
      <View />
    </>
  );
}
