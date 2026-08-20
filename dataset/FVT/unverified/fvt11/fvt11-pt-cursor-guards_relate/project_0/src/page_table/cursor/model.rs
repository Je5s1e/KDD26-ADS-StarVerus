use vstd::prelude::*;

use vstd_extra::prelude::{TreePath};
use aster_common::prelude::{
    AbstractState, PageTableNode, PageTableModel, PageTableTreePathModel, PageTableTreeModel,
    PageTableNodeModel, pte_index, page_size_at_level,
};

use super::super::{
    node::model::{NR_ENTRIES, NR_LEVELS, PAGE_SIZE},
};

verus! {

pub tracked struct ConcreteCursor {
    pub tracked locked_subtree: PageTableNodeModel,
    pub tracked path: PageTableTreePathModel,
    // TODO: Add the fields of the model
    pub ghost level: int,                           // ghost field: current level of the cursor
    pub ghost va: int,                              // ghost field: current virtual address
    pub ghost guard_level: int,                     // ghost field: level up to which locks are held
    pub ghost barrier_start: int,                   // ghost field: start of locked virtual address range
    pub ghost barrier_end: int,                     // ghost field: end of locked virtual address range
}

impl ConcreteCursor {
    // A type invariant is a rule that must always be true for a type’s valid objects.
    pub open spec fn inv(self, s: AbstractState) -> bool {
        &&& self.path.inv()
        &&& s.page_table.tree@.on_tree(self.locked_subtree@)
        &&& s.page_table.get_nodes(self.path).len() == self.path.len() + 1
        // TODO: add specification for tracked struct
        &&& 0 < self.level <= self.guard_level
        &&& self.guard_level < NR_LEVELS as int
        &&& self.barrier_start <= self.va < self.barrier_end
        &&& self.va % (PAGE_SIZE as int) == 0
        &&& self.va % (page_size_at_level::<NR_LEVELS>(self.level as int) as int) == 0
        &&& self.barrier_start < self.barrier_end
        &&& self.barrier_start % (PAGE_SIZE as int) == 0
        &&& self.barrier_end % (PAGE_SIZE as int) == 0
        &&& self.level == NR_LEVELS as int - self.path.len()
        &&& self.va == self.path.vaddr()
        &&& self.guard_level == NR_LEVELS as int - self.locked_subtree@.level
    }

    // TODO: add specification
    pub open spec fn is_aligned_at_level(&self, level: int) -> bool {
        self.va % (page_size_at_level::<NR_LEVELS>(level as int) as int) == 0
    }

    pub open spec fn is_in_barrier(&self, addr: int) -> bool {
        self.barrier_start <= addr < self.barrier_end
    }

    pub open spec fn can_move_forward(&self) -> bool {
        self.va + page_size_at_level::<NR_LEVELS>(self.level) <= self.barrier_end
    }

    pub open spec fn pop_level_spec(self) -> ConcreteCursor {
        let (tail, popped) = self.path.inner.pop_tail();
        ConcreteCursor {
            locked_subtree: self.locked_subtree,
            path: PageTableTreePathModel { inner: popped },
            level: self.level + 1,
            va: self.va,
            guard_level: self.guard_level,
            barrier_start: self.barrier_start,
            barrier_end: self.barrier_end,
        }
    }
}

} // verus!