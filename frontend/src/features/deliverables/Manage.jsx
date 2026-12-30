import { useSearchParams } from 'react-router';

import PageHead from '../../shared/ui/PageHead';
import StepNav from '../../shared/ui/StepNav';
import Tabs from '../../shared/ui/Tabs';
import Files from './Files';
import Makers from './Makers';

export default function Manage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get('tab') === 'makers' ? 'makers' : 'files';
  return (
    <>
      <StepNav />
      <PageHead label="04 / YOUR DELIVERABLES" title="결과물 및 제조사 관리">저장한 기획서를 폴더별로 정리하고, 맞춤 제조사 후보를 확인하세요.</PageHead>
      <Tabs label="결과물 메뉴" items={[['files', '저장한 문서'], ['makers', '맞춤 제조사 추천']]} value={tab} onChange={(key) => setParams(key === 'files' ? {} : { tab: key })} />
      {tab === 'files' ? <Files /> : <Makers />}
    </>
  );
}
