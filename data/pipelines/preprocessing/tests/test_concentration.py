"""_concentration.find: 성분 바로 옆의 배합 농도만 뽑는지"""

import _concentration
import pytest


@pytest.mark.parametrize(("inci", "sentence", "expected"), [
    ("NIACINAMIDE", "A 5% niacinamide cream was applied for 4 weeks.", [5.0]),
    ("PANTHENOL", "Creams containing dexpanthenol (5%) reduce symptoms.", [5.0]),
    ("NIACINAMIDE", "The serum has niacinamide (0.2%, w/w) in water.", [0.2]),
    ("RETINOL", "Topical 0.05% retinol and 0.3% retinol were compared.", [0.05, 0.3]),
    ("BAKUCHIOL", "The formulation used bakuchiol at 0.2%.", [0.2]),
    ("SODIUM DNA (PDRN)", "An eye cream containing 0.1% PDRN-850K.", [0.1]),
    ("NIACINAMIDE", "The cream gave a 32% increase in the niacinamide diffusivity.", []),   # 다른 수치
    ("NIACINAMIDE", "The commonest topical actives were niacinamide (38.3%).", []),   # 사용률
    ("RETINOL", "Subjects used the cream or a 0.3% retinol-free control.", []),
    ("ASCORBIC ACID", "Oral 5% vitamin C was compared with a cream.", []),   # 먹는 것
    ("SALICYLIC ACID", "Cells were treated with 2% salicylic acid.", []),   # 바르는 제품이 아님
    ("UREA", "A 90% urea cream.", []),
    ("KOJIC ACID", "PMC13813150 PMC13813150.1 A Cream Containing 3% Kojic Acid", []),   # 논문 정보 글자
])
def test_find(inci, sentence, expected):
    assert _concentration.find(inci, sentence) == expected
