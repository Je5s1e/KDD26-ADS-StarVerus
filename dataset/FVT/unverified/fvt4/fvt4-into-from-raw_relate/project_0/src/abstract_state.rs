use vstd::prelude::*;

use super::page::model::*;
use super::page::meta::model::*;
use super::common::*;

verus! {

/// The tracked struct of the AbstractState.
pub tracked struct AbstractState {
    pub ghost meta_slots: Map<int, MetaSlotModel>,
    pub ghost pages: Map<int, PageModel>,
    pub ghost max_pages: int,
    pub ghost errors: Seq<&'static str>,
    pub ghost context_id: int,
    pub ghost thread_id: int,
}

} // verus!
verus! {

impl AbstractState {
    
    pub open spec fn max_page_invariants(&self) -> bool {
        0 < self.max_pages && self.max_pages <= MAX_NR_PAGES
    }

    pub open spec fn pages_invariants(&self) -> bool {
        &&& forall|i: int|
            {
                0 <= i && i < MAX_NR_PAGES ==> {
                    #[trigger] self.pages.dom().contains(i) && self.pages[i].index == i
                        && self.pages[i].inv()
                }
            }
    }

    pub open spec fn meta_slots_invariants(&self) -> bool {
        &&& forall|i: int|
            {
                0 <= i && i < MAX_NR_PAGES ==> {
                    #[trigger] self.meta_slots.dom().contains(i) && self.meta_slots[i].address == i
                        * PAGE_SIZE && self.meta_slots[i].inv()
                }
            }
    }

    // A type invariant is a rule that must always be true for a type’s valid objects.
    pub open spec fn inv(&self) -> bool {
        // TODO: add specification for tracked struct
        &&& self.max_page_invariants()
        &&& self.pages_invariants()
        &&& self.meta_slots_invariants()
    }

    pub open spec fn has_error(&self) -> bool {
        self.errors.len() > 0
    }

    pub open spec fn get_meta_slot(&self, idx: int) -> MetaSlotModel {
        self.meta_slots[idx]
    }

    pub open spec fn contains_meta_slot(&self, idx: int) -> bool {
        self.meta_slots.contains_key(idx)
    }

    pub open spec fn valid_index(&self, idx: int) -> bool {
        0 <= idx < MAX_NR_PAGES as int
    }

}

#[cfg(FALSE)]
pub fn panic(Tracked(s): Tracked<AbstractState>, msg: &str) -> (res: Tracked<AbstractState>)
{
    Tracked(AbstractState { errors: s.errors.push(msg), ..s })
}

} // verus!